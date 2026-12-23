"""The GREG body: a persistent host process on hardware Alfonso owns.

HARDWARE -> macOS/Linux -> supervisor (launchd/systemd/supervisord) -> THIS HOST
         -> Kernel (ledger, spine, policy, Gate) -> capabilities -> authorized effects

The host owns process lifecycle, scheduling, waiting and recovery. It owns no
policy. Its durable identity is the retained ledger + enrolled founder key +
missions, so the host process, the disk or the whole machine can be replaced and
the institution resumes from history ("immortality" as continuity, not a claim).

Interfaces never need to stay open: the founder CLI (or a future Mac/phone
client) drops Ed25519-signed commands into ``inbox/``; the host verifies and
applies them on its next tick. Exit codes are the supervisor contract:

    0   deliberate stop (founder BODY_STOP or local STOP file): do not restart
    !=0 crash: the supervisor restarts the host, which reconciles and resumes

Shutdown authority is never conditioned: STOP, SIGTERM and SIGKILL always win.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import errno
import hashlib
import json
from greg import untrusted_json
import os
from pathlib import Path
import secrets
import signal
import stat
import sys
import threading
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from compiler.ucl_compiler import compile_constitution
from events.spine import EventSpine
from greg import anchor, asks, compute, dataplane, doctor, gravity, improvement, metrics, models, presence, sop, tribunal
from greg.authority import AuthorityOffice
from greg.capabilities import BUILTINS, CapabilityRegistry, SecretBroker
from greg.founder import FounderAuthError, FounderVerifier, instant, key_id, spent_nonce, validate_device_grant
from greg.genesis import Genesis
from greg.journal import Journal, iso, utcnow
from greg.missions import MissionEngine, MissionError
from greg import kill_conditions
from greg import revocation   # its own line: the D-LIC-1 draft patch is anchored on the import line above
from greg import bottlenecks  # its own line, for the same reason
from greg.workers import WORKER_CONFINEMENT, confinement_mode
from identity.machine_passport import PassportRegistry
from provenance.commit_witness import WitnessSigner
from provenance.ledger import EvidenceLedger, WriterConflict, sha256_json

KERNEL_ROOT = Path(__file__).resolve().parents[1]
BODY_VERSION = "greg-body/0.1.0"
# How often `greg run` retries the ledger while another process holds its writer (H.G7, the supervisor): an orphan
# left running by a killed supervisor, or a command that briefly opened the body. One retry costs one constitution
# compile, about 15 ms.
STANDBY_POLL_SECONDS = 1.0
HOST_KEYS_SECONDS = 60.0       # how often a running body asks the host's own store whether a model key changed


class BodyError(RuntimeError):
    pass


def founder_keys(journal: Journal) -> dict[str, str]:
    """Current founder keys from the one retained enrollment/rotation history (#138 b8a0ccd)."""
    keys = {}
    for event in journal.replay("founder."):
        data = event.payload
        if event.type == "greg.founder.enrolled":
            keys[data["key_id"]] = data["public_key"]
        elif event.type == "greg.founder.key_rotated":
            keys.pop(data["old_key_id"], None)
            keys[data["new_key_id"]] = data["new_public_key"]
    return keys


# Crash-loop breaker (acceptance H.G5). supervisord, systemd and launchd restart a crashing body forever. Once
# CRASH_LOOP_BOOTS main-loop boots in a row (no clean stop between them) ended without a clean stop within
# CRASH_LOOP_WINDOW_SECONDS, the next boot holds the body: it keeps running, stays observable and reads its inbox,
# ticks no mission, and raises one founder ask. Only a signed BODY_RESUME lifts the hold (RESUME_LIFTS: the founder
# key, or a device key delegated BODY_RESUME, greg/founder.py DEVICE_KINDS). The hold is the breaker's own record,
# never shown as the founder's.
CRASH_LOOP_BOOTS = 5          # above deliberate use: the founder runbook kill -9s a body three times in minutes
CRASH_LOOP_WINDOW_SECONDS = 600
BREAKER = "crash-loop breaker"
RESUME_LIFTS = "a signed BODY_RESUME: the founder key, or a device key the founder delegated BODY_RESUME to"
HOLD_ASK = "CRASH_LOOP_HOLD"  # no DECISION answers it (greg/missions.py NOT_ANSWERABLE); BODY_RESUME withdraws it
# A body restored from a backup (greg/recovery.py) holds itself; Body._after_restore lets only the founder key lift it.
RESTORE_LIFTS = "a BODY_RESUME signed by the founder key and issued after the restore (a device key cannot lift it)"

# The separate-process appraiser (greg/appraisal.py) judges a closure VERIFIED or REFUTED, and a failure closure
# (mission.unmet) VERIFIED_UNMET or REFUTED. A run killed, timed out or without a readable verdict judged nothing
# (acceptance H.G7): it is one unavailable attempt, retried on a later tick, and after APPRAISAL_ATTEMPTS of them the
# closure is recorded appraised UNAVAILABLE (final, never VERIFIED). The appraiser also answers UNAVAILABLE itself
# when it ran nothing for a capability that is not ATTACHED (``not_run_by_appraiser``): recorded at once, never
# VERIFIED, and appraised again only after the founder attaches that capability. That later appraisal reads a later
# world; when the world no longer agrees the appraiser answers UNAVAILABLE once more (``appraised_late``), and that
# one is final.
APPRAISER_VERDICTS = ("VERIFIED", "VERIFIED_UNMET", "REFUTED")
APPRAISAL_ATTEMPTS = 3
# A run that gave no verdict may have held the loop for up to APPRAISAL_TIMEOUT_SECONDS. So that a hung appraiser
# cannot hold the loop tick after tick (a founder STOP or pause waits behind it), a tick runs no further appraiser
# once one run in it gave no verdict after holding the loop APPRAISAL_HELD_SECONDS or more (a run that failed at once
# cost the loop nothing, and the tick's other closures are still judged), and a closure's next run after any run that
# gave no verdict waits APPRAISAL_RETRY_SECONDS * 2**(attempt-1) after that run's recorded time (read from the
# ledger, so a restart keeps the wait). The bound and the final UNAVAILABLE are unchanged (acceptance H.G7).
APPRAISAL_RETRY_SECONDS = 300
APPRAISAL_HELD_SECONDS = 10
STOP_JOIN_SECONDS = 60       # a stopped body waits this long for its interrupted workers to record their outcomes
APPRAISAL_TIMEOUT_SECONDS = 120


def _appraisal_retry_due(failed: dict) -> datetime:
    """When the closure whose latest run (``failed``, a mission.appraisal_unavailable payload) gave no verdict may be
    appraised again: APPRAISAL_RETRY_SECONDS * 2**(attempt-1) after that run's recorded time. A record without a
    readable time (written before the time was kept) is due at once: the bound still ends its retries."""
    try:
        at = datetime.fromisoformat(str(failed.get("at")).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    attempt = failed.get("attempt") if isinstance(failed.get("attempt"), int) and failed["attempt"] > 0 else 1
    return at + timedelta(seconds=APPRAISAL_RETRY_SECONDS * 2 ** (attempt - 1))


def not_run_by_appraiser(verdict) -> dict:
    """capability id -> why, when this is the appraiser's own answer that it ran nothing in the name of a capability
    this body does not leave ATTACHED (greg/appraisal.py ``_withheld``), so the closure is neither verified nor
    refuted. Empty for every other verdict, and for a run that gave none.

    Such an answer is recorded at once as appraised UNAVAILABLE: it is not a failed run, so it uses none of the
    APPRAISAL_ATTEMPTS and is not repeated on the next tick. ``Body._reattached_closures`` has the closure appraised
    again after the founder attaches what was not run."""
    if not isinstance(verdict, dict) or verdict.get("verdict") != "UNAVAILABLE":
        return {}
    named = verdict.get("not_run")
    return named if isinstance(named, dict) else {}


def appraised_late(verdict) -> dict:
    """What the appraiser said was not established, when this is its own answer that it appraised a closure too late
    to refute it: the closure had waited for a capability to be attached again, and the world as read afterwards no
    longer agrees (greg/appraisal.py ``_waited_on``). Empty for every other verdict.

    Recorded at once, like any verdict the appraiser gave. It names no capability to wait for, so on its own it is
    final: ``_reattached_closures`` never has the closure appraised again."""
    if not isinstance(verdict, dict) or verdict.get("verdict") != "UNAVAILABLE":
        return {}
    late = verdict.get("appraised_late")
    return late if isinstance(late, dict) else {}


def appraiser_answered(verdict) -> bool:
    """True for a verdict the appraiser itself gave: VERIFIED, VERIFIED_UNMET, REFUTED, or one of its two own
    UNAVAILABLE answers. A run that was killed, timed out or printed anything else judged nothing (acceptance H.G7)."""
    return isinstance(verdict, dict) and (verdict.get("verdict") in APPRAISER_VERDICTS
                                          or bool(not_run_by_appraiser(verdict)) or bool(appraised_late(verdict)))


def unfinished_main_loop_boots(journal: Journal, now: datetime) -> list[str]:
    """Main-loop boots in a row that never recorded a clean stop, within the window.

    The run restarts at a pause or resume, and at a main-loop boot that recorded a clean stop: "in a row" means
    no clean stop between them. Only boots made by ``Body.run`` count: an embedded or test host that opens the body
    and boots it without the main loop is not a process lifetime under a supervisor."""
    stopped = {e.payload["boot_id"] for e in journal.replay("body.stopped")}
    recent: list[dict] = []
    for event in journal.replay("body."):
        if event.type in ("greg.body.paused", "greg.body.resumed"):
            recent = []
        elif event.type == "greg.body.booted" and event.payload.get("main_loop"):
            if event.payload["boot_id"] in stopped:
                recent = []           # a clean lifetime ends the run
            else:
                recent.append(event.payload)
    floor = now - timedelta(seconds=CRASH_LOOP_WINDOW_SECONDS)
    return [b["boot_id"] for b in recent if datetime.fromisoformat(b["at"].replace("Z", "+00:00")) >= floor]


def crash_loop_hold(journal: Journal) -> dict | None:
    """The breaker's hold when it is the pause in force; None otherwise (a founder pause is not a hold)."""
    toggles = [e for e in journal.replay("body.") if e.type in ("greg.body.paused", "greg.body.resumed")]
    last = toggles[-1] if toggles else None
    if last is not None and last.type == "greg.body.paused" and last.payload.get("by") == BREAKER:
        return last.payload
    return None


def body_pauses(journal: Journal, *, pause_file: bool) -> list[dict]:
    """Every body-level pause in force, each with what lifts it: the active constraint of every active mission."""
    toggles = [e for e in journal.replay("body.") if e.type in ("greg.body.paused", "greg.body.resumed")]
    out = []
    if toggles and toggles[-1].type == "greg.body.paused":
        hold = toggles[-1].payload
        out.append({"by": BREAKER, "why": hold.get("why"), "lifted_by": RESUME_LIFTS} if hold.get("by") == BREAKER
                   else {"by": "restore hold", "why": hold.get("reason"), "lifted_by": RESTORE_LIFTS}
                   if "restore_id" in hold
                   else {"by": "body paused (signed BODY_PAUSE)", "lifted_by": RESUME_LIFTS})
    if pause_file:
        out.append({"by": "PAUSE file in the body home", "lifted_by": "removing that file on this machine"})
    return out


def hold_ask(hold: dict) -> dict:
    """The one founder ask a crash-loop hold raises, derived only from the hold record (greg/asks.py contract).

    Asking grants nothing: no DECISION answers it, and only a signed BODY_RESUME lifts the hold (which withdraws
    this ask). Deterministic, so a boot after a crash between the hold and its ask records the same ask."""
    boot_id = hold["boot_id"]
    return {"request_id": "req-hold-" + sha256_json({"crash_loop_hold": boot_id})[7:23], "kind": HOLD_ASK,
            "mission_id": None, "action_id": None, "scope_digest": sha256_json({"crash_loop_hold": boot_id}),
            "why_now": hold["why"],
            "recommendation": "read the repeated failure in the body's error log (logs/body.err.log in the body "
                              "home under launchd or supervisord; journalctl --user under systemd), fix its "
                              "cause, then sign BODY_RESUME",
            "alternatives": ["fix the cause, then sign BODY_RESUME (greg resume, or Resume in Mission Control)",
                             f"sign BODY_RESUME as is: if the cause remains, the breaker holds again after "
                             f"{CRASH_LOOP_BOOTS} more unfinished boots",
                             "sign BODY_STOP: the body exits and its supervisor does not restart it",
                             "do nothing: the body stays held"],
            "authority_requested": {"body": "resume (a signed BODY_RESUME)", "spend": "none"},
            "consequence_of_no_response": "the body stays held: it reads its inbox and runs no mission step; "
                                          "missions stay durable",
            "evidence": {"hold_boot_id": boot_id, "unfinished_boots": hold.get("unfinished_boots", []),
                         "window_seconds": hold.get("window_seconds")},
            "created_at": hold["at"], "reality_status": "RECORDED_LOCAL_MESSAGE"}


# S24.A4 (directive 2026-10-28 section 24, "Do not hard-code stale hardware assumptions"): a designation names the
# embodiment it was signed on; a boot on another one records the move and asks the founder. Nothing is re-designated,
# paused or revoked by the body itself: only a founder-signed BODY_DESIGNATE naming the move re-designates.
MOVE_ASK = "BODY_MOVED"
MOVE_NOT_ANSWERABLE = ("a body move is not settled by a decision: sign BODY_DESIGNATE with {\"purpose\": "
                       "\"first_founder_body\", \"after_move\": <move_id>} on the body to re-designate it, or move "
                       "the body home back to its designated machine (the ask is then withdrawn)")


def current_designation(journal: Journal) -> dict | None:
    """The designation in force: the latest body.designated record (the first designation, or the latest
    founder-signed re-designation after a move). None when the body was never designated."""
    prior = journal.replay("body.designated")
    return prior[-1].payload if prior else None


def designated_embodiment(designation: dict) -> dict:
    """The embodiment a designation was signed on. A designation recorded before the field existed still names its
    platform and (later) device class; what it does not name is unknown, never assumed equal (doctor.embodiment_changes)."""
    return designation.get("embodiment") or {"platform": designation.get("platform"),
                                             "device_class": designation.get("device_class")}


def open_moves(journal: Journal) -> list[dict]:
    """Recorded body moves still waiting on the founder: neither withdrawn (the body came back, moved on again, or
    was re-designated) nor answered by a re-designation."""
    withdrawn = {e.payload["request_id"] for e in journal.replay("decision.withdrawn")}
    redesignated = {e.payload.get("after_move") for e in journal.replay("body.designated")}
    return [e.payload for e in journal.replay("body.moved")
            if e.payload["request_id"] not in withdrawn and e.payload["move_id"] not in redesignated]


def move_ask(move: dict) -> dict:
    """The one founder ask a recorded body move raises, derived only from the move record (greg/asks.py contract).
    Asking grants nothing, and no DECISION answers it (Body._dispatch refuses one: MOVE_NOT_ANSWERABLE)."""
    return {"request_id": move["request_id"], "kind": MOVE_ASK, "mission_id": None, "action_id": None,
            "scope_digest": sha256_json({"body_move": move["move_id"]}),
            "why_now": (f"this body booted on an embodiment other than the one its designation was signed on "
                        f"(differs in: {', '.join(move['differs'])}); its designation is not carried to new "
                        f"hardware on its own"),
            "recommendation": ("if you moved this body on purpose, sign BODY_DESIGNATE with after_move "
                               f"{move['move_id']} on it; if you did not, treat the body home as copied and "
                               "check where it came from before signing anything"),
            "alternatives": [f"re-designate: a founder-signed BODY_DESIGNATE with {{\"purpose\": "
                             f"\"first_founder_body\", \"after_move\": \"{move['move_id']}\"}}",
                             "move the body home back to its designated machine: the next boot withdraws this ask",
                             "sign BODY_STOP: the body exits and its supervisor does not restart it",
                             "do nothing: the designation stays on the old embodiment and this ask stays open"],
            "authority_requested": {"body": "re-designate this body as the first founder body (a founder-signed "
                                            "BODY_DESIGNATE naming this move)", "spend": "none"},
            "consequence_of_no_response": "the designation keeps naming the old embodiment; the body is not "
                                          "re-designated, paused or stopped by this ask",
            "evidence": {"move_id": move["move_id"], "differs": move["differs"], "designated": move["designated"],
                         "observed": move["observed"], "designation_digest": move["designation_digest"],
                         "boot_id": move["boot_id"]},
            "created_at": move["at"], "reality_status": "RECORDED_LOCAL_MESSAGE"}


# What a paused or held body contains instead of exiting (Body._contained, Body._set_aside), and how each clears.
# Neither clearing lifts anything: only a signed BODY_RESUME lifts a pause or a hold.
FAULT_CLEARS = ("fix the cause named by error and site; while it lasts it is recorded again at each boot, and a "
                "body that is not paused exits on it (the breaker counts that boot)")
FAULTED_CLEARS = ("not accepted as a command: read the file, sign the command again if you meant one, then remove "
                  "the file this entry names, on this machine")
FAULTED_APPLIED_CLEARS = ("accepted and applied (the ledger has it); only moving the file to inbox/processed failed: "
                          "do not sign it again; remove the file this entry names, on this machine")
FAULTED_UNREADABLE_CLEARS = ("inbox/faulted cannot be listed: restore its permissions on this machine; until then "
                             "files set aside there are not shown")


FAULTED_SUFFIX = ".faulted"   # a file set aside in place when inbox/faulted cannot take it: outside the *.json read


def contained_faults(journal: Journal, layout: "Layout") -> list[dict]:
    """The faults a paused or held body contained and that still stand, each with how to clear it (greg status).

    A turn fault stands for the latest boot until a resume (each boot records it again while its cause lasts,
    and a running body exits on it instead). A file set aside stands while it is in inbox/faulted, recorded or
    not (the body moves it before it records it)."""
    turn: list[dict] = []
    for event in journal.replay("body."):
        if event.type in ("greg.body.booted", "greg.body.resumed"):
            turn = []
        elif event.type == "greg.body.fault_contained":
            turn.append({"fault": "turn", **{k: event.payload.get(k) for k in ("error", "site", "state", "boot_id",
                                                                               "at")},
                         "clear_with": FAULT_CLEARS})
    recorded = {e.payload["kept_as"]: e.payload for e in journal.replay("command.faulted")}
    files, unreadable = [], []
    try:
        files = [f"inbox/faulted/{p.name}" for p in sorted(layout.faulted.iterdir())] if layout.faulted.is_dir() else []
    except OSError as exc:   # the case a set-aside falls back from; status must still answer
        unreadable = [{"fault": "inbox/faulted unreadable", "error": f"{type(exc).__name__}: {exc}"[:300],
                       "clear_with": FAULTED_UNREADABLE_CLEARS}]
    files += [f"inbox/{p.name}" for p in sorted(layout.inbox.glob("*" + FAULTED_SUFFIX))]   # set aside in place
    return turn + unreadable + [{"fault": "inbox file set aside", "file": name,
                    **{k: (recorded.get(name) or {}).get(k) for k in ("sha256", "error", "state", "at")},
                    **({"applied": True} if (recorded.get(name) or {}).get("applied") else {}),
                    "clear_with": FAULTED_APPLIED_CLEARS if (recorded.get(name) or {}).get("applied")
                    else FAULTED_CLEARS} for name in files]


def device_delegations(journal: Journal) -> dict[str, dict]:
    """Currently delegated device keys (enrolled by the founder key, not revoked).
    Expiry is enforced at verification time, so an expired delegation is listed but unusable.

    A key delegated again after a revocation carries ``signed_not_before``: this body's clock when it recorded the
    re-delegation (``at``). A command whose ``issued_at`` is earlier never verifies again (FounderVerifier), so
    neither a token signed under the revoked delegation nor one signed while the key stood revoked reactivates.
    The anchor is that processing time, not the enrollment envelope's ``issued_at``: the founder may sign the
    re-delegation before the revocation, and an envelope anchor would then reactivate tokens signed between that
    envelope and the revocation; subtracting the founder clock-skew allowance (five minutes) would reactivate
    tokens signed in the five minutes before the re-delegation. The body records a re-delegation only after the
    revocation and after the founder signed it, so on one clock the processing time is the latest of these
    instants and refuses every token they refuse (a founder clock ahead of the body's, within the allowed skew,
    is the exception). Its cost: a command signed after the founder signed the
    re-delegation but before this body recorded it, or by a device whose clock runs behind this body's, is
    refused and must be signed again. A token whoever held the key forward-dated is not one this rule can tell
    from a new one: re-delegate only a key that was not compromised; a compromised device gets a new key.
    A re-delegation record with no readable ``at`` (a legacy or foreign record) refuses everything the key signs
    (greg.founder.signed_before_delegation). greg.appraisal._devices_before re-derives the same rule, and
    greg.goal_gravity.founder_facts from the signed commands, anchored at the later of the re-delegation's
    ``accepted_at`` and this record's ``at`` (the same clock reading), refusing everything when neither is readable;
    the mission fold reads it there."""
    devices, revoked = {}, set()
    for event in journal.replay("device."):
        if event.type == "greg.device.enrolled":
            kid = event.payload["device_key_id"]
            devices[kid] = ({**event.payload, "signed_not_before": event.payload.get("at")} if kid in revoked
                            else event.payload)
        elif event.type == "greg.device.revoked":
            revoked.add(event.payload["device_key_id"])
            devices.pop(event.payload["device_key_id"], None)
    return devices




def revocation_candidates(paths) -> list[dict]:
    """The DEVICE_REVOKE and ROTATE_FOUNDER_KEY envelopes among these inbox files, in file order, unverified: read
    first, verified later by the caller (a rotation decides which founder key a later revocation must be signed by).

    Read without following a link and without waiting on a FIFO; a file that is not one regular, bounded JSON
    object is passed over (whoever applies the inbox reads it and refuses it)."""
    found = []
    for path in paths:
        try:      # the applier's own reader and parser: a file counted here is one the inbox can apply, and back
            envelope = _parse_inbox(_read_inbox_file(path))
        except (OSError, ValueError):
            continue
        if isinstance(envelope, dict) and envelope.get("kind") in ("DEVICE_REVOKE", "ROTATE_FOUNDER_KEY"):
            found.append(envelope)
    return found


def pending_revocations(candidates, verifier: FounderVerifier, *, now: datetime) -> frozenset[str]:
    """Device keys revoked by a founder-signed DEVICE_REVOKE still waiting in the inbox: they sign nothing more.

    Revocation wins. The inbox is applied in file-name order. Since 2026-11-13 a name starts with when the file
    arrived (arrival_name); before, it started with the signer's own ``issued_at``, which a device sets itself, and a
    file can still be placed in the inbox under any name by whoever writes there. A device being revoked could
    therefore have its command applied before the founder's revocation, in the same pass over the inbox or on the
    restart after a crash. So a
    device key that such a revocation names is refused everywhere a command or a read is verified (the body's
    ``apply``, greg serve), whatever the order, until the revocation is recorded and the key is simply gone.

    Only a revocation counts, read under the founder keys as a waiting ROTATE_FOUNDER_KEY before it in file order will
    have left them: those are the founder commands that change who may sign. The other commands that
    only narrow (BODY_PAUSE, BODY_STOP, NODE_REVOKE, CAPABILITY_DETACH, a narrowing LIFECYCLE or GOAL_CONTROL, a
    rejecting DECISION) change what the body does, never whether a device's signature verifies: a device command
    applied before one of them was signed by a key still delegated, and which of the two comes first stays file-name
    order, that is, arrival order. A device command that arrives after the founder's narrowing command in the same
    pass is applied after it and can undo it, as it could in the next pass (a founder question: whether, within one
    pass, the founder's narrowing command should prevail). Moving them ahead of device commands would let a delegated device's BODY_RESUME or LIFECYCLE
    resume, applied after the founder's pause, undo it. Every founder command keeps file-name order as well: a
    revocation moved ahead of the founder's own earlier DEVICE_ENROLL of the same key would be refused, or let that
    enrollment in after it, and leave the key delegated.

    A candidate counts only when it verifies (signature, body, lifetime, unspent nonce), which for DEVICE_REVOKE
    means signed by the founder key (no device may sign it: DEVICE_KINDS), and names exactly one ``device_key_id``:
    a file nobody signed changes who may sign nothing. One whose nonce is already spent was recorded, and the key it
    names is already gone from the delegations."""
    revoked = set()
    # The founder keys as they will stand when each candidate is applied in this pass: a ROTATE_FOUNDER_KEY earlier in
    # file order that verifies is applied first, as apply applies it (the first enrolled key out, the new key in), so
    # a revocation signed by the key it enrolls verifies then. Read here the same way, or such a revocation counts for
    # nothing here and a device's command is applied before it (re-check of 8f72ceff, N1).
    keys = dict(verifier.enrolled)
    for envelope in candidates:
        current = FounderVerifier(body_id=verifier.body_id, enrolled=keys, seen_nonce=verifier.seen_nonce,
                                  devices=verifier.devices)
        kind = envelope.get("kind")
        try:
            current.verify(envelope, now=now, expected_kind=kind)
            principal = current.principal(envelope, now=now)
        except Exception:     # untrusted bytes: whatever fails to verify counts for nothing (apply refuses it)
            continue
        body = envelope["body"]
        if kind == "ROTATE_FOUNDER_KEY":
            new_hex = body.get("new_public_key") if isinstance(body, dict) else None
            try:
                new_id = key_id(new_hex) if isinstance(new_hex, str) else None
            except (ValueError, FounderAuthError):   # apply refuses a rotation to a malformed key; keys stay as they are
                new_id = None
            if principal == "founder" and keys and new_id is not None:
                keys.pop(next(iter(keys)))
                keys[new_id] = new_hex
        else:
            # every body DEVICE_REVOKE accepts, a suspected compromise included (re-check of 48d66f5f, F1: only
            # an exact {"device_key_id"} counted, so `greg device revoke --suspected-compromise` did not win)
            try:
                kid, _ = revocation.revoke_fields(body)
            except MissionError:
                continue          # apply refuses it too
            revoked.add(kid)
    return frozenset(revoked)


# A founder-signed GOAL or GOAL_CONTROL the body verified and then rejected (it would widen authority, it
# duplicates a goal, ...) consumes its nonce: re-dropping the retained file later, after the state that
# refused it changed (a revoke, a supersede), must not apply it without a new signature.
NONCE_CONSUMED_ON_REJECT = ("GOAL", "GOAL_CONTROL")


def consumed_nonces(journal: Journal) -> set[str]:
    """Nonces a command may not reuse: every accepted command's, and every verified-then-rejected
    GOAL / GOAL_CONTROL's (``command.rejected`` carrying ``consumed``). ``spent_nonce`` is the per-record
    rule, shared with the goal tick's re-derivation (greg/goal_gravity.py ``founder_facts``)."""
    out = set()
    for e in journal.replay("command.accepted") + journal.replay("command.rejected"):
        nonce = spent_nonce(e.type, e.payload)
        if nonce is not None:
            out.add(nonce)
    return out


class Layout:
    def __init__(self, home: str | Path):
        self.home = Path(home).expanduser().resolve()
        self.config = self.home / "body.json"
        self.device_key = self.home / "device_ed25519.pem"
        self.witness_key = self.home / "witness.key"
        self.ledger = self.home / "ledger.jsonl"
        self.inbox = self.home / "inbox"
        self.processed = self.inbox / "processed"
        self.rejected = self.inbox / "rejected"
        self.faulted = self.inbox / "faulted"   # files a paused or held body could not ingest; made when needed
        self.outbox = self.home / "outbox"
        # Untrusted data a running body reads on each tick (dataplane.ingest): never a command, never authority.
        # Made by the first drop_intake; a body without it simply has nothing to read.
        self.intake = self.home / "intake"
        self.intake_done = self.intake / "ingested"
        self.intake_refused = self.intake / "refused"
        self.workspace = self.home / "workspace"
        self.artifacts = self.home / "artifacts"
        self.secrets = self.home / "secrets.json"
        self.heartbeat = self.home / "heartbeat.json"
        self.stop_file = self.home / "STOP"
        self.pause_file = self.home / "PAUSE"

    def read_config(self) -> dict:
        """This body's configuration; a home ``greg init`` never made is a one-line refusal, not a traceback."""
        try:
            raw = self.config.read_text()
        except FileNotFoundError:
            raise BodyError(f"no body at {self.home}: run `greg init` first "
                            "(greg/CHROMEBOOK_FIRST_MISSION.md section 1)") from None
        return json.loads(raw)


def _private_write(path: Path, data: bytes):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


# Filesystems on which Linux may keep serving its cached view of a file after another machine replaces or deletes it,
# by the type statfs(2) reports (what `stat -f -c %t` prints): 9p and every FUSE filesystem (ChromeOS shares
# /mnt/chromeos over 9p or virtio-fs, which is FUSE), NFS, SMB and the cluster filesystems. The evidence ledger checks
# only that cached view there, so recorded evidence could vanish without notice. greg/chromebook/install.sh refuses
# the same list.
_SHARED_FILESYSTEMS = {
    0x01021997: "9p", 0x65735546: "FUSE: virtio-fs, sshfs and the like", 0x6969: "NFS", 0x517B: "SMB",
    0xFF534D42: "CIFS", 0xFE534D42: "SMB2", 0x00C36400: "Ceph", 0x5346414F: "AFS", 0x6B414653: "kAFS",
    0x0BD00BD0: "Lustre", 0x01161970: "GFS2", 0x7461636F: "OCFS2", 0x73757245: "Coda", 0x20030528: "OrangeFS",
}


def _statfs_type(path: str) -> int | None:
    """The filesystem type statfs(2) reports for ``path``: the kernel's answer for the mount the path resolves to.
    None where it cannot be asked (not Linux, or the call fails)."""
    if not sys.platform.startswith("linux"):
        return None
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    buf = ctypes.create_string_buffer(512)            # struct statfs: 120 bytes on 64-bit Linux, f_type first
    if libc.statfs(os.fsencode(path), buf) != 0:
        return None
    return ctypes.c_long.from_buffer(buf).value & 0xFFFFFFFF


def shared_filesystem(path: str | Path) -> str | None:
    """The shared or network filesystem holding ``path`` (or the nearest ancestor that exists), else None."""
    p = Path(path).expanduser().absolute()
    while not os.path.exists(p) and p != p.parent:
        p = p.parent
    return _SHARED_FILESYSTEMS.get(_statfs_type(str(p)))


def refuse_shared_home(home: str | Path) -> None:
    """A body home's ledger must be the file this machine sees, not a cached view of another machine's."""
    if (shared := shared_filesystem(home)) is not None:
        raise BodyError(f"the body home {Path(home).expanduser()} is on a shared or network filesystem ({shared}); "
                        "keep it on this machine's own disk, inside Linux files (the default is ~/.uniimente/greg)")


def init_body(home: str | Path, *, read_roots: list[str], deliver_root: str | Path | None = None,
              local_model: str | None = None, confined_egress: bool = False,
              worker_confinement: str = "required") -> dict:
    """Create a new body directory. Refuses to overwrite an existing body.

    ``deliver_root`` is the founder-visible folder where deliverables (briefs,
    reports) land; it defaults to ``<home>/deliveries``. GREG never writes
    anywhere else outside its own workspace.
    """
    if local_model is not None:
        from greg.models import OllamaRoute
        OllamaRoute(local_model)  # validate before creating any body files or identity
    layout = Layout(home)
    if layout.config.exists():
        raise BodyError(f"a body already exists at {layout.home}")
    refuse_shared_home(layout.home)
    for d in (layout.home, layout.inbox, layout.processed, layout.rejected, layout.outbox, layout.workspace):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(layout.home, 0o700)
    device = Ed25519PrivateKey.generate()
    _private_write(layout.device_key, device.private_bytes(serialization.Encoding.PEM,
                                                           serialization.PrivateFormat.PKCS8,
                                                           serialization.NoEncryption()))
    _private_write(layout.witness_key, secrets.token_bytes(32))
    public = device.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    compiled = compile_constitution(str(KERNEL_ROOT))
    config = {"body_id": "body-" + key_id(public)[8:24], "device_public_key": public,
              "created_at": iso(utcnow()), "constitution_hash": compiled.constitution_hash,
              "read_roots": [str(Path(r).expanduser().resolve()) for r in read_roots],
              "deliver_root": str(Path(deliver_root or layout.home / "deliveries").expanduser().resolve()),
              "version": BODY_VERSION}
    if local_model is not None:
        config["models"] = {"order": ["ollama"], "ollama_model": local_model}
    if confined_egress:
        config["confined_egress"] = True
    if worker_confinement not in WORKER_CONFINEMENT:
        raise ValueError(f"worker_confinement must be one of {', '.join(WORKER_CONFINEMENT)}")
    if worker_confinement == "supervised":
        # The founder's choice, made once at init: a worker the #157 envelope cannot confine runs under process
        # supervision instead of being refused. Every such run's report says what was not confined.
        config["worker_confinement"] = "supervised"
    _private_write(layout.config, json.dumps(config, indent=2).encode())
    return config


def egress_relay(home: Path, config: dict):
    """#26: the body's one relay when the founder enabled confined egress, else None. Chained through a mandated proxy
    when the environment declares one. The console process builds the same relay over the same hash-chained journal
    (appends are locked across processes) so its model calls are decided and journaled alike.

    Every namespace this process builds from now on hides this body's home (its secrets, keys and ledger)."""
    from foundry.systems.relay_door import hide_from_namespaces
    hide_from_namespaces(home)
    if not config.get("confined_egress"):
        return None
    from foundry.systems.segmentation import Journal as EgressJournal, Relay, policy_from_manifests, \
        proxy_from_environment
    return Relay(policy_from_manifests(), EgressJournal(Path(home) / "egress-journal.jsonl"),
                 proxy=proxy_from_environment())


INBOX_FILE_BYTES = 4 * 1024 * 1024    # a signed command is kilobytes; greg serve accepts 64 KiB at most


class InboxEntryRefused(OSError, ValueError):
    """An inbox entry that is a symbolic link or larger than INBOX_FILE_BYTES: unread, and refused like a malformed
    command. It is an OSError, so whoever counts the inbox passes over it, and a ValueError, so the applier rejects
    it (moved to rejected/, recorded) instead of the body exiting on it: a refusal the body can always file needs no
    restart (re-check of 6933be8c, F1: a linked founder command led to a crash-loop hold, and a 5 MiB file, rejected
    cleanly before, made the running body exit). Only an entry that is not a file at all (a FIFO, a directory, a
    device) still raises a plain OSError."""


def _read_inbox_file(path: Path) -> bytes:
    """The bytes of one inbox file, opened without following a link and without waiting: an entry that is not one
    bounded regular file (a FIFO, a directory, a device, a symbolic link, more than INBOX_FILE_BYTES) raises OSError
    at once, as a directory always did, so a running body exits on it for the crash-loop breaker to count and a
    held body sets it aside. Read with a plain open, a FIFO with no writer held the tick forever, and the BODY_STOP
    or BODY_RESUME behind it was never read (re-check of 48d66f5f, F3).

    Every reader of the inbox uses this one, the pending-revocation count included, so a file is read the same way
    by whoever counts it and whoever applies it (re-check of bdfca22d, L1: a revocation behind a link, or padded
    past the count's own bound, was applied without having been counted as pending)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise InboxEntryRefused(errno.ELOOP, "inbox entry is a symbolic link", str(path)) from None
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "inbox entry is not a regular file", str(path))
        if info.st_size > INBOX_FILE_BYTES:
            raise InboxEntryRefused(errno.EFBIG, f"inbox entry is larger than {INBOX_FILE_BYTES} bytes", str(path))
        chunks, total = [], 0
        while chunk := os.read(fd, 1 << 16):
            total += len(chunk)
            if total > INBOX_FILE_BYTES:     # grew while being read
                raise InboxEntryRefused(errno.EFBIG, f"inbox entry is larger than {INBOX_FILE_BYTES} bytes", str(path))
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def read_heartbeat(layout: "Layout") -> dict | None:
    """The heartbeat file as one JSON object, or None. The body writes it, but whoever can write the body's home can
    replace it, so it is read as untrusted: missing, unreadable, nested too deep or not an object, it is no heartbeat
    (an unreadable heartbeat is not evidence; greg/presence.py). Every reader uses this one (re-check of 6933be8c,
    F6: the morning report, `greg status` and `greg presence` raised on a heartbeat a deep document replaced)."""
    try:
        value = untrusted_json.loads(layout.heartbeat.read_text())
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _parse_inbox(raw: bytes):
    """One inbox file's JSON, decoded as the body applies it: UTF-8 only (no BOM, no UTF-16), nested too deep refused
    as unreadable (ValueError)."""
    return untrusted_json.loads(raw.decode("utf-8"))


class Body:
    def __init__(self, home: str | Path, *, clock=None, builder=None, monotonic=None):
        self.layout = Layout(home)
        self.monotonic = monotonic or time.monotonic   # excludes host sleep: presence.note_gap compares it
        if not self.layout.config.exists():
            raise BodyError("no body here; run `greg init` first")
        self.config = self.layout.read_config()
        # Bodies created before deliverables existed deliver inside their own home.
        self.deliver_root = Path(self.config.get("deliver_root") or self.layout.home / "deliveries")
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._builder_factory = builder if callable(builder) and not hasattr(builder, "build") else None
        self.builder = builder
        self.stop_requested = False
        # The turn lock: held for a whole turn, and by a background dispatch everywhere but inside its adapter
        # (greg.background). The ledger, the Gate and the MissionBook are entered by one thread at a time.
        self._turn = threading.Lock()
        self.ledger = None

    # -- open / close ------------------------------------------------------------
    def open(self):
        self.compiled = compile_constitution(str(KERNEL_ROOT))
        if self.compiled.constitution_hash != self.config["constitution_hash"]:
            raise BodyError("Constitution changed since this body was created; an explicit founder-approved "
                            "migration is required (history is bound to the old constitution)")
        self._require_published_head()
        refuse_shared_home(self.layout.home)
        # One writer. A final line torn by power loss or SIGKILL was never acknowledged:
        # quarantine its bytes and continue instead of crash-looping under the supervisor.
        self.ledger = EvidenceLedger(self.compiled.constitution_hash, str(self.layout.ledger), tail="quarantine")
        self.spine = EventSpine(self.ledger)
        self.passports = PassportRegistry()
        self.identity = self.passports.issue(kind="process", creator="greg-body", owner_organ="uniimente-kernel",
                                             legal_principal="alfonso_lopez", declared_capabilities=[],
                                             budget_ceiling_usd=0.0, consequence_class="read_only")
        self.journal = Journal(self.spine, actor=self.identity.passport_id)
        # As the one writer, before any capability can read a workspace: remove the credential files and scratch
        # homes a call left when the process running it was killed mid-call.
        from greg.mcp_tools import sweep_leftovers
        removed = sweep_leftovers(self.layout.workspace)
        if removed:
            self.journal.record("mcp.leftovers_removed", {
                "directories": removed, "why": "a call ended with its process killed; its credential files and "
                                               "scratch home were removed before anything could read them"},
                key=["leftovers", sha256_json(removed), len(self.journal.replay("mcp.leftovers_removed"))])
        signer = WitnessSigner(key=self.layout.witness_key.read_bytes(), env="production")
        self.registry = CapabilityRegistry()
        self.office = AuthorityOffice(compiled=self.compiled, passports=self.passports, signer=signer,
                                      ledger=self.ledger, registry=self.registry)
        from greg.cognition.catalog import initial_state
        for manifest, adapter in BUILTINS.values():
            self.registry.register(manifest, adapter, state=initial_state(manifest.capability_id))
        self._apply_capability_states()
        self.secrets = SecretBroker(self.layout.secrets, audit=self._credential_used)
        self.egress = self._egress_relay()      # before the builder: paid model routes reach providers through it
        if self._builder_factory is None and self.egress is not None and hasattr(self.builder, "egress"):
            self.builder.egress = self.egress   # a ready builder that reaches a provider (Claude Code) gets it too
        self._refresh_builder()
        self.genesis = Genesis(journal=self.journal, registry=self.registry, workspace_root=self.layout.workspace,
                               builder=self.builder, read_roots=self.config["read_roots"])
        self.genesis.restore()
        self.engine = MissionEngine(journal=self.journal, office=self.office, registry=self.registry,
                                    secrets=self.secrets, workspace_root=self.layout.workspace,
                                    read_roots=tuple(self.config["read_roots"]), genesis=self.genesis,
                                    deliver_root=self.deliver_root, artifact_root=self.layout.artifacts)
        self.engine.cognition_model = models.effective_route_config(self.config.get("models"), self.journal)
        self.engine.egress = self.egress
        self.engine.worker_confinement = confinement_mode(self.config.get("worker_confinement"))
        self.engine.selector = self._gravity_order
        self.genesis.expansion_hold = lambda: kill_conditions.suspension(self.journal, answers=self.engine.book.answers)
        return self

    def _gravity_order(self, missions) -> list[str]:
        """Goal Gravity orders this tick's signed missions; each change of the ranking (order, learned
        reliability or exclusions) is a ledger fact a verifier can re-derive from the ledger before it.

        This is #178's ordering (``greg.gravity.select``). #175's persistent-goal binding
        (``greg/goal_gravity.py``) is a separate mechanism that caches itself on ``body._goal_gravity``;
        both run, and neither adds, drops or widens a mission.

        A failure here never stops the missions: the engine keeps its static order and every
        unselected tick is recorded, so it is visible rather than silent."""
        try:
            selection = gravity.select(missions, self.journal)
        except Exception as exc:
            why = f"{type(exc).__name__}: {exc}"[:300]
            prior = len(self.journal.replay("gravity.unavailable"))
            self.journal.record("gravity.unavailable", {"why": why}, key=["unavailable", prior, why])
            return []
        recorded = self.journal.replay("gravity.ranked")
        last = recorded[-1].payload if recorded else None
        if selection["ranking"] and (last is None or last["ranking"] != selection["ranking"]
                                     or last["excluded"] != selection["excluded"]):
            self.journal.record("gravity.ranked", selection, key=["ranked", len(recorded), sha256_json(selection)])
        return [row["mission_id"] for row in selection["ranking"]]

    def _credential_used(self, use: dict) -> None:
        """One fact per credential release or refusal: which handle, for whom, toward which hosts; never the value.

        Called on the turn: every capability that is given a credential runs inline (greg.background moves only
        workers and builders off it, and neither gets one), and model routes take their key when they are built."""
        fact = {**use, "at": iso(self.clock())}
        self.journal.record("credential.used", fact, key=["used", len(self.journal.replay("credential.used"))])

    def _egress_relay(self):
        return egress_relay(self.layout.home, self.config)

    def _require_published_head(self):
        """Refuse history rolled back behind the ledger head this body last published (heartbeat.json).

        Recovery stage 2 (workflows/shutdown-recovery.yaml) needs the chain valid up to the sealed head, and on
        failure no normal-state restoration. The heartbeat names the head of the last turn, or the clean stop, of
        the previous process. That record was fsynced into the ledger before the heartbeat was written, and a
        torn-tail quarantine only removes bytes no append acknowledged, so it is in every honest history of this
        body. A ledger without it was truncated, restored from an older copy or forked; it is refused before
        anything is written to it, on every start, until a person on this machine restores the history or removes
        the heartbeat. Whatever state the heartbeat reports counts alike: RUNNING after a SIGKILL or power loss,
        STOPPED after a clean stop, PAUSED or HELD (the tests pin RUNNING and STOPPED, and a truncated ledger; a
        PAUSED or HELD heartbeat and a deleted ledger take the same path but are not tested on their own).

        Window: Body.run writes the heartbeat once per turn, so the head it names trails the ledger by the records
        appended since: at most one turn's, or a boot's and its first turn's. A rollback that removes only those
        records is not detected here. A guard against rollback by accident or a stale copy, not against someone
        who can rewrite both files (greg/anchor.py witnesses cover that). An unreadable heartbeat is not evidence
        (presence). Cost: a start reads and verifies the whole chain twice, here and in the writer's own open."""
        published = (read_heartbeat(self.layout) or {}).get("ledger_head")
        if not isinstance(published, str):
            return
        if self.layout.ledger.exists():
            reader = EvidenceLedger(self.compiled.constitution_hash, str(self.layout.ledger), read_only=True,
                                    tail="ignore")
            try:
                if reader.find(published) is not None:
                    return
            finally:
                reader.close()
        raise BodyError(f"the ledger head {published} this body last published (heartbeat.json) is not in this "
                        "ledger: its history was rolled back, truncated or replaced. The body stays down and "
                        "writes nothing; restore the ledger that contains that head, or, if this history is the "
                        "one to keep, remove heartbeat.json on this machine")

    def _usable_model_keys(self) -> dict:
        """The keys a route could be built with now. The file is read each turn. The host's own store costs a process,
        and can hang while locked, so it is asked once a minute at most, less often the longer it takes, and only for
        a provider the founder selected. A route checks its own key before each call, so this decides only how soon a
        new key is taken up, never how long a withdrawn one is used."""
        from greg.model_keys import KEY_HANDLES

        def usable(handle: str, **where):       # a store that cannot be read offers no key; it never ends the body
            try:
                return self.secrets.usable(handle, **where)
            except Exception:
                return None
        keys = {handle: usable(handle) for handle in KEY_HANDLES.values()}
        if self.monotonic() >= self._host_keys_due:
            began = self.monotonic()
            order = models.effective_route_config(self.config.get("models"), self.journal).get("order", ())
            self._host_keys = {handle: usable(handle, host_store=True)
                               for provider, handle in KEY_HANDLES.items() if provider in order and keys[handle] is None}
            now = self.monotonic()
            self._host_keys_due = now + max(HOST_KEYS_SECONDS, 60 * (now - began))
        return {handle: key or self._host_keys.get(handle) for handle, key in keys.items()}

    def _drop_withdrawn_model_keys(self) -> None:
        """A model route keeps the key it was built with, so a key the founder removed or replaced, or that expired,
        while the body runs would stay in use until a restart. The routes are rebuilt when that happens."""
        if self._builder_factory is not None and self._usable_model_keys() != self._model_keys:
            self._refresh_builder()

    def _refresh_builder(self):
        """Replace the model adapter, never the mission engine, ledger or authority office."""
        self._host_keys_due = 0.0
        self._model_keys = self._usable_model_keys()
        if self._builder_factory is not None:
            try:
                config = {**self.config, "models": models.effective_route_config(self.config.get("models"), self.journal)}
                # A confined body hands its relay to the factory; one that cannot take it builds nothing (fail closed).
                extra = {"egress": self.egress} if getattr(self, "egress", None) is not None else {}
                self.builder = self._builder_factory(self.secrets, config, **extra)
            except Exception as exc:
                why = f"{type(exc).__name__}: {exc}"[:300]
                self.builder = None
                self.journal.record("genesis.builder", {"available": False, "why": why}, key=["unavailable", why])
        router = getattr(self.builder, "router", None)
        if router is not None and hasattr(router, "observe"):
            for event in self.journal.replay("model.route"):
                router.observe(event.payload)
            from greg import model_keys        # a refused key is benched until a new one is stored, and recorded
            model_keys.attach(router, self.journal)
        if hasattr(self, "genesis"):
            self.genesis.builder = self.builder

    def close(self):
        # Every dispatch running off the turn stops and records its outcome before the ledger closes, whatever ended
        # the body (an error included): the turn lock is not held while they finish, since they need it to record.
        background = self.engine.background if getattr(self, "engine", None) is not None else None
        if background is not None and background.running and not background.shut:
            # Once shut down (Body.run did, before it recorded body.stopped and sealed the ledger), it is not waited
            # for again: what is still running then writes nothing more and is reconciled on restart.
            background.shutdown(STOP_JOIN_SECONDS)
        with self._turn:     # a dispatch that outlived even that cannot be mid-write while the ledger closes
            if self.ledger is not None:
                self.ledger.close()
                self.ledger = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def _apply_capability_states(self):
        for event in self.spine.replay("greg.capability.state"):
            cid = event.payload["capability_id"]
            if cid in self.registry.manifests:
                self.registry.set_state(cid, event.payload["state"])

    # -- founder identity ----------------------------------------------------------
    def enrolled_keys(self) -> dict[str, str]:
        return founder_keys(self.journal)

    def enroll_founder(self, public_hex: str) -> dict:
        """Trust-on-first-use by whoever controls this body's filesystem."""
        if self.enrolled_keys():
            raise BodyError("a founder key is already enrolled; rotation needs a signed ROTATE_FOUNDER_KEY")
        kid = key_id(public_hex)
        record = {"key_id": kid, "public_key": public_hex, "ceremony": "trust-on-first-use (local filesystem)",
                  "at": iso(self.clock()), "body_id": self.config["body_id"]}
        self.journal.record("founder.enrolled", record, key=kid)
        return record

    def device_keys(self) -> dict[str, dict]:
        return device_delegations(self.journal)

    def _seen_nonce(self, nonce: str) -> bool:
        return nonce in consumed_nonces(self.journal)

    def verifier(self, *, revoking=()) -> FounderVerifier:
        return FounderVerifier(body_id=self.config["body_id"], enrolled=self.enrolled_keys(),
                               seen_nonce=self._seen_nonce, devices=self.device_keys(), revoking=revoking)

    def revoking(self, paths=None) -> frozenset[str]:
        """Device keys a verified founder DEVICE_REVOKE waiting in the inbox revokes (pending_revocations)."""
        paths = sorted(self.layout.inbox.glob("*.json")) if paths is None else paths
        candidates = revocation_candidates(paths)
        return pending_revocations(candidates, self.verifier(), now=self.clock()) if candidates else frozenset()

    # -- commands ------------------------------------------------------------------
    def apply(self, envelope: dict, *, channel: str = "direct", revoking=None) -> dict:
        """Verify one signed founder command and apply it (idempotent on replay of the same file).

        ``revoking``: the device keys revoked by founder revocations still waiting in the inbox, as read once for a
        pass over the inbox; read from the inbox now when not given. A command such a key signed is refused."""
        digest = sha256_json(envelope)
        # Only a record carrying this very envelope and its nonce, as this method writes one, makes a replay of the
        # file a no-op: a bare record naming the digest cannot silently drop the founder's command.
        prior = [e.payload for e in self.journal.replay("command.accepted") if e.payload.get("digest") == digest
                 and isinstance(e.payload.get("envelope"), dict) and sha256_json(e.payload["envelope"]) == digest
                 and e.payload.get("nonce") == envelope.get("nonce")]
        if prior:
            if envelope.get("kind") == "DECISION":
                self.engine.book.rebuild()
                if not any(a.get("command_digest") == digest for a in self.engine.book.answers.values()):
                    # an acceptance someone else wrote for this very envelope, with no answer the book counts: its
                    # nonce is spent there, so re-applying cannot help; say so instead of dropping it silently
                    raise MissionError("this signed decision is already recorded as accepted, but no answer counts "
                                       "for it; sign your answer again")
            return {"status": "ALREADY_APPLIED", "digest": digest}
        now = self.clock()
        verifier = self.verifier(revoking=self.revoking() if revoking is None else revoking)
        env = verifier.verify(envelope, now=now)
        principal = verifier.principal(env, now=now)
        kind, body = env["kind"], env["body"]
        self._after_restore(env, kind, principal)
        # Commands are applied before the next tick's rebuild; a request raised during the
        # previous tick must already be visible, or a fast approval is refused as "unknown".
        # A STOP authenticated mid-tick (while a worker runs) must not rebuild in-flight state.
        if kind != "BODY_STOP":
            self.engine.book.rebuild()
        try:
            result = self._dispatch(kind, body, digest, principal=principal, envelope=env, now=now)
        except (MissionError, ValueError, KeyError, TypeError) as exc:
            if kind in NONCE_CONSUMED_ON_REJECT:   # verified, then refused: the nonce is spent (ingest_inbox records it)
                exc.consumed = {"kind": kind, "digest": digest, "nonce": env["nonce"], "signer": principal}
            raise
        self.journal.record("command.accepted", {"kind": kind, "digest": digest, "nonce": env["nonce"],
                                                  "founder_key_id": env["founder_key_id"], "signer": principal,
                                                  "issued_at": env["issued_at"], "accepted_at": iso(now),
                                                  "envelope": env, "channel": channel,   # body: env["body"]
                                                  "result": result}, key=digest)
        if kind == "DECISION":   # the answer counts from its acceptance (MissionBook): Goal Gravity reads it this tick
            self.engine.book.rebuild()
        return {"status": "APPLIED", "digest": digest, "result": result}

    def _after_restore(self, env: dict, kind: str, principal: str) -> None:
        """A body restored from a backup (greg/recovery.py) knows nothing after its recovery point: it refuses any
        command issued before the restore, which the original may already have applied, and only the founder key
        releases the restore hold."""
        restores = self.journal.replay("body.restored")
        if not restores:
            return
        restore = restores[-1].payload
        if instant(env["issued_at"]) < instant(restore["restored_at"]):
            raise FounderAuthError(f"issued before this body was restored from a backup at {restore['restored_at']}: "
                                   "the original may already have applied it; sign it again if it is still wanted")
        if kind == "BODY_RESUME" and principal != "founder" and self._restore_hold():
            raise FounderAuthError("only the founder key releases a restore hold")

    def _restore_hold(self) -> bool:
        state = [e for e in self.journal.replay("body.") if e.type in ("greg.body.paused", "greg.body.resumed")]
        return bool(state) and state[-1].type == "greg.body.paused" and "restore_id" in state[-1].payload

    def _dispatch(self, kind: str, body: dict, digest: str, *, principal: str = "founder",
                  envelope: dict | None = None, now: datetime | None = None):
        if kind == "MISSION":
            return {"mission_id": self.engine.register(body, digest)}
        if kind == "DECISION":
            asked = self.engine.book.requests.get(body.get("request_id")) if isinstance(body, dict) else None
            if (asked or {}).get("kind") == MOVE_ASK:        # an "approve" would re-designate nothing
                raise MissionError(MOVE_NOT_ANSWERABLE)
            self.engine.answer(body, digest, signer=principal)   # some asks only the founder key answers
            return {"request_id": body["request_id"]}
        if kind == "LIFECYCLE":
            self.engine.lifecycle(body, digest)
            return {"mission_id": body["mission_id"], "state": body["state"]}
        if kind == "REALIZATION":
            # evidence only: the observed values of one retained forecast, or the realized objective of one
            # construction answer, labelled by source; it scores the method's calibration or world competence and
            # changes no mission, capability or authority
            from greg.cognition.settlement import record_realization, record_resolution
            if "resolves" in body:
                # a correction of a disputed construction outcome: it accepts one independent observation already
                # recorded, or invalidates the named reports; every fact stays on the record
                if set(body) - {"receipt", "resolves", "accept", "note"}:
                    raise MissionError("a resolution takes receipt, resolves, accept and note")
                payload = record_resolution(self.journal, receipt=body.get("receipt"), resolves=body.get("resolves"),
                                            accept=body.get("accept"), note=body.get("note", ""),
                                            command_digest=digest,
                                            issued_at=(envelope or {}).get("issued_at"))
                return {"receipt": payload["receipt"], "resolves": payload["resolves"], "accept": payload["accept"]}
            if set(body) - {"receipt", "realized", "source", "note"}:
                raise MissionError("a realization takes receipt, realized, source and note")
            payload = record_realization(self.journal, receipt=body.get("receipt"), realized=body.get("realized"),
                                         source=body.get("source", "founder_reported"), note=body.get("note", ""),
                                         command_digest=digest)
            return {"receipt": payload["receipt"], "cognitive_receipt": payload.get("cognitive_receipt"),
                    **({"compile_receipt": payload["compile_receipt"]} if "compile_receipt" in payload else {}),
                    **({"met": payload["met"]} if "met" in payload else {})}
        if kind == "CRITIQUE":
            record = tribunal.critique(self.journal, self.engine, body, digest)
            if record.get("epistemic"):   # founder evidence advances the held-out learning loop now
                improvement.learn(self.journal, self.ledger, self.clock())
            return record
        if kind in ("CAPABILITY_GRANT", "CAPABILITY_GRANT_REVOKE"):
            from greg import method_grant
            apply = method_grant.apply_grant if kind == "CAPABILITY_GRANT" else method_grant.apply_revoke
            return apply(self, body, digest, now or self.clock())
        if kind in ("CAPABILITY_ATTACH", "CAPABILITY_DETACH"):
            cid = body.get("capability_id")
            if cid not in self.registry.manifests:
                raise MissionError("unknown capability")
            if kind == "CAPABILITY_ATTACH" and self.registry.state[cid] not in ("VERIFIED", "DETACHED", "ATTACHED"):
                raise MissionError("only verified capabilities may be attached")
            state = "ATTACHED" if kind == "CAPABILITY_ATTACH" else "DETACHED"
            self.registry.set_state(cid, state)
            self.journal.record("capability.state", {"capability_id": cid, "state": state, "by": "founder command",
                                                     "command_digest": digest}, key=[cid, state, digest])
            if state == "ATTACHED":   # an open deficit this attach clears is resolved now (packet G1)
                self.genesis.founder_attached(cid, now)
            return {"capability_id": cid, "state": state}
        if kind == "BODY_PAUSE":
            self.journal.record("body.paused", {"command_digest": digest}, key=digest)
            return {"paused": True}
        if kind == "BODY_RESUME":
            self.journal.record("body.resumed", {"command_digest": digest}, key=digest)
            answered = {e.payload["request_id"] for e in self.journal.replay("decision.")
                        if e.type in ("greg.decision.answered", "greg.decision.withdrawn")}
            for ask in self.journal.replay("decision.requested"):   # the resume lifted the hold its ask was about
                rid = ask.payload["request_id"]
                if ask.payload.get("kind") == HOLD_ASK and rid not in answered:
                    self.journal.record("decision.withdrawn", {
                        "request_id": rid, "mission_id": None, "why": "a signed BODY_RESUME lifted the hold",
                        "evidence": {"command_digest": digest}, "at": iso(self.clock())}, key=[rid, "withdrawn"])
            return {"paused": False}
        if kind == "BODY_DESIGNATE":
            after = body.get("after_move") if isinstance(body, dict) else None
            if body != {"purpose": "first_founder_body"} and not (
                    isinstance(after, str) and body == {"purpose": "first_founder_body", "after_move": after}):
                raise MissionError("body designation must name exactly the first founder body purpose")
            prior = self.journal.replay("body.designated")
            for event in prior:
                if event.payload["command_digest"] == digest:
                    # Power loss after the designation event but before command.accepted:
                    # the same signed envelope can finish its acceptance on replay.
                    self._settle_redesignated_moves()
                    return event.payload
            if after is None and prior:
                raise MissionError("the first body is already designated; do not silently replace it (after a "
                                   "body move, re-designate with after_move naming the recorded move)")
            if after is not None:
                return self._redesignate(after, digest)
            record = {"body_id": self.config["body_id"], "platform": os.uname().sysname,
                      "device_class": doctor.device_class(),   # informational; never part of founder_body
                      "embodiment": doctor.embodiment(),       # what a later boot compares with (S24.A4)
                      "purpose": body["purpose"], "command_digest": digest, "at": iso(self.clock())}
            self.journal.record("body.designated", record, key=[self.config["body_id"], "first"])
            return record
        if kind == "BODY_STOP":
            # A founder stop is terminal until a human on this machine clears it: it must survive
            # login, reboot and supervisor restarts (launchd RunAtLoad would otherwise resume all
            # missions). A plain SIGTERM (e.g. an OS shutdown) is not a founder stop and is not persisted.
            self.stop_requested = True
            record = {"command_digest": digest, "at": iso(self.clock()),
                      "clear_with": "greg run --clear-stop  (or: greg start --local)"}
            tmp = self.layout.stop_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"reason": "signed founder BODY_STOP", **record}))
            tmp.replace(self.layout.stop_file)
            self.journal.record("body.stop_persisted", record, key=[digest, "stop"])
            return {"stop": True, "persisted": True}
        if kind == "NODE_ENROLL":
            return compute.enroll_node(self.journal, body, digest)
        if kind == "NODE_REVOKE":                # founder key only (DEVICE_KINDS excludes it)
            return compute.revoke_node(self.journal, body, digest, now=now)
        if kind == "SOP_RATIFY":
            return sop.ratify(self.journal, body, digest)
        if kind == "FOUNDER_TIER":               # founder key only (DEVICE_KINDS excludes it)
            from greg.founder import FOUNDER_TIER_BODY
            if body != FOUNDER_TIER_BODY:
                raise MissionError(f"a founder-tier attestation is exactly {FOUNDER_TIER_BODY}")
            # The accepted command (its signer and key id) is the record greg.metrics.founder_tier reads.
            return {**FOUNDER_TIER_BODY, "authority_changed": False}
        if kind == "TREASURY_REQUIREMENTS":      # founder key only (DEVICE_KINDS excludes it)
            from greg.venture_books import validate_requirements
            declared = validate_requirements(body)
            self.journal.record("treasury.requirements", {**declared, "command_digest": digest}, key=digest)
            return {**declared, "money_moved": False, "authority_changed": False}
        if kind == "MODEL_ROUTE_SET":
            selection = models.validate_route_selection(body)
            self.journal.record("model.configured", {"selection": selection, "command_digest": digest}, key=digest)
            self._refresh_builder()
            return {"selection": selection, "builder_configured": self.builder is not None,
                    "console_refreshes_before_draft_or_sign": True, "authority_changed": False}
        if kind == "DEVICE_ENROLL":  # only the founder key can sign this kind (DEVICE_KINDS excludes it)
            grant = validate_device_grant(body, now=self.clock())
            if grant["device_key_id"] in self.enrolled_keys() or grant["device_key_id"] in self.device_keys():
                raise MissionError("key already enrolled; revoke before re-delegating")
            # ``at`` is the instant this command is accepted at (``accepted_at``): a re-delegation's signed_not_before
            # (device_delegations), and founder_facts reads the same instant from the acceptance record.
            self.journal.record("device.enrolled", {**grant, "command_digest": digest,
                                                    "at": iso(now if now is not None else self.clock())},
                                key=[grant["device_key_id"], digest])
            # A key once revoked as a suspected compromise is delegated again on the founder's signature, like any
            # other; the result says what that means and names its reviews (greg status shows it under the review).
            suspected = revocation.suspected_reviews(self.journal, self.engine.book, grant["device_key_id"])
            return {"device_key_id": grant["device_key_id"], "kinds": grant["kinds"], "expires_at": grant["expires_at"],
                    **({"warning": revocation.SUSPECTED_AGAIN, "integrity_reviews": suspected} if suspected else {})}
        if kind == "DEVICE_REVOKE":
            # Founder policy 2026-11-11: from this record on, nothing the key approved and that was not yet used
            # authorizes a new effect (the mission fold derives that from the record, greg/missions.py); what
            # already ran under it keeps its receipts. ``suspected_compromise`` also opens a retrospective review.
            kid, suspected = revocation.revoke_fields(body)
            revoked = self.journal.retained("device.revoked", [kid, digest])
            if revoked is None:       # else: this very command revoked it before a stop; finish its acceptance
                marks = None
                if kid not in self.device_keys():
                    # A suspicion that arises after the key was revoked: the same command with suspected_compromise
                    # opens the review of that standing revocation, once. It revokes nothing more.
                    marks = revocation.unreviewed_revocation(self.journal, kid) if suspected else None
                    if marks is None:
                        raise MissionError("revocation needs exactly one currently delegated device_key_id"
                                           + (", or a revoked one whose revocation has no integrity review yet"
                                              if suspected else ""))
                revoked = self.journal.record("device.revoked", {
                    "device_key_id": kid, "command_digest": digest, "at": iso(self.clock()),
                    **({revocation.SUSPECTED: True} if suspected else {}),
                    **({"marks_revocation": marks} if marks else {})}, key=[kid, digest])
            revocation.settle(self.journal, self.engine.book)
            voided = sorted(rid for rid, v in self.engine.book.voided.items()
                            if v["voided_by"].get("revocation_command") == digest)
            return {"device_key_id": kid, "revoked": True, **({"voided_requests": voided} if voided else {}),
                    **({"integrity_review": revocation.review_id(revoked)} if suspected else {})}
        if kind == "ANCHOR_CONFIGURE":
            try:
                return anchor.configure(self.journal, body, digest)
            except anchor.AnchorError as exc:
                raise MissionError(str(exc)) from None
        if kind == "ROTATE_FOUNDER_KEY":
            new_hex = body["new_public_key"]
            # signed_not_before guards a key only while it is a device key: rotated in, a key that is or was a
            # delegated device would make its unexpired device tokens verify again, as founder commands.
            if key_id(new_hex) in {e.payload["device_key_id"] for e in self.journal.replay("device.enrolled")}:
                raise MissionError("this key is or was a delegated device key: rotate the founder key to a new key")
            old = next(iter(self.enrolled_keys()))
            self.journal.record("founder.key_rotated", {"old_key_id": old, "new_key_id": key_id(new_hex),
                                                        "new_public_key": new_hex, "command_digest": digest},
                                key=digest)
            return {"new_key_id": key_id(new_hex)}
        if kind in ("GOAL", "GOAL_CONTROL"):
            # A persistent goal bound to signed missions (ADR-GOAL-GRAVITY-002). GOAL is founder-key only;
            # a device may sign GOAL_CONTROL only to narrow a goal (the binding checks the principal).
            from greg import goal_gravity
            return goal_gravity.command(self, kind, body, digest, signer=principal, envelope=envelope, now=now)
        raise MissionError(f"unsupported command kind {kind}")

    def _stop_now(self) -> bool:
        if not self.stop_requested and not self.layout.stop_file.exists() and self.ledger is not None:
            # Extracted from #157: the stop check of a turn that runs an adapter inline (a tick() caller outside the
            # main loop, or any capability the main loop does not run off its turn). While that adapter runs, only
            # pending founder-signed STOP commands are authenticated; every other command waits for the next tick.
            # A worker the main loop runs off its turn polls Background.stop_for instead, and the following turns
            # keep ingesting commands: a cancel of its mission or a detach of its capability interrupts it
            # (MissionEngine.interrupt_withdrawn); nothing else changes an act the Gate already admitted.
            self.ingest_inbox(only_kind="BODY_STOP")
        return self.stop_requested or self.layout.stop_file.exists()

    def paused(self) -> bool:
        if self.layout.pause_file.exists():
            return True
        state = [e.type for e in self.journal.replay("body.") if e.type in ("greg.body.paused", "greg.body.resumed")]
        return bool(state) and state[-1] == "greg.body.paused"

    def ingest_inbox(self, *, only_kind: str | None = None) -> list[dict]:
        """Apply the signed commands waiting in the inbox, in file-name order (``only_kind``: only that kind).

        Revocation wins over that order: the device keys every verified founder DEVICE_REVOKE among these files
        revokes are read before any file is applied, and a command one of them signed is refused wherever its file
        sorts, before or after the revocation (pending_revocations says why, and why only a revocation counts)."""
        results = []
        stuck = self.__dict__.setdefault("_stuck", set())   # files this process could neither ingest nor set aside
        paths = sorted(self.layout.inbox.glob("*.json"))
        revoking = self.revoking(paths)
        for path in paths:
            if path.name in stuck:
                continue
            try:
                outcome = self._ingest_one(path, only_kind=only_kind, revoking=revoking)
            except Exception as exc:   # anywhere in the file's handling, its rejection path included
                if not self.paused():
                    raise     # a running body exits on it: its supervisor restarts it and the breaker counts the boot
                try:
                    outcome = self._set_aside(path, exc)
                except Exception as failed:
                    # it can be neither read nor moved (a name too long to extend, no permission): skip it for the
                    # life of this process, so the files behind it, a signed resume among them, are still read
                    stuck.add(path.name)
                    outcome = self._stuck_file(path, exc, failed)
            if outcome is None:          # another kind, while only ``only_kind`` is read: left in the inbox
                continue
            results.append(outcome)
        return results

    def _dropped(self) -> set:
        """Signed commands and untrusted intake items waiting: a new one wakes the run loop before its tick."""
        return set(self.layout.inbox.glob("*.json")) | set(self.layout.intake.glob("*.json"))

    def ingest_intake(self) -> list[dict]:
        """Read up to INTAKE_PER_TICK untrusted items dropped into intake/ into the data plane, oldest name first.

        Each item is one JSON file {"source", "channel", "content"}. It is retained as evidence exactly as the
        stopped-body intake retains it (dataplane.ingest: may_command and may_grant false, instruction-shaped text
        quarantined), then moved to intake/ingested. A file that is not one regular, bounded, well-formed item is
        moved to intake/refused with a recorded reason. A crash between retaining and moving re-reads the file,
        and the data plane returns the retained fact instead of recording it twice."""
        if not self.layout.intake.is_dir():
            return []
        results = []
        unfiled = self.__dict__.setdefault("_intake_unfiled", set())   # items this process could not file
        for path in sorted(p for p in self.layout.intake.glob("*.json") if p.name not in unfiled)[:INTAKE_PER_TICK]:
            raw, why = _read_intake(path)
            item = None
            if why is None:
                try:
                    item = untrusted_json.loads(raw)
                except (ValueError, RecursionError):  # nested too deep is not JSON GREG can read either
                    why = "not JSON"
            if why is None:
                why = _intake_shape(item)
            if why is None:
                results.append(dataplane.ingest(self.journal, source=item["source"], content=item["content"],
                                                channel=item["channel"]))
                self._file_intake(path, self.layout.intake_done, unfiled)
                continue
            digest = hashlib.sha256(raw).hexdigest() if raw is not None else None
            self.journal.record("external.intake_refused", {"file": path.name[:120], "why": why,
                                                             "content_sha256": digest},
                                key=[path.name[:120], digest, why])
            self._file_intake(path, self.layout.intake_refused, unfiled)
        return results

    def _file_intake(self, path: Path, folder: Path, unfiled: set) -> None:
        """File one intake item; one that cannot be filed (its folder replaced by a link, no permission) is recorded
        once and skipped for the life of this process. Intake has no set-aside, so the OSError was raised out of
        every tick and every resume until the file was deleted by hand (re-check of 02efc535, findings 4 and 5).
        The item is data only, and re-reading it after a restart returns the fact already retained."""
        try:
            _move(path, folder)
        except Exception as exc:        # any fault filing it, not only OSError (re-check of 37a8e43c)
            unfiled.add(path.name)
            reason = f"{type(exc).__name__}: {exc}"[:300]
            key = [path.name[:120], folder.name, reason]
            try:
                if self.journal.retained("external.intake_unfiled", key) is None:
                    self.journal.record("external.intake_unfiled", {"file": path.name[:120], "folder": folder.name,
                                                                    "why": reason}, key=key)
            except Exception:
                pass        # the skip stands even when the ledger cannot take the record

    def _stuck_file(self, path: Path, exc: Exception, failed: Exception) -> dict:
        error = f"{type(exc).__name__}: {exc}"[:300] + f"; set-aside failed: {type(failed).__name__}: {failed}"[:200]
        site = f"inbox file {path.name[:120]} (skipped by this process)"
        digest = sha256_json({"error": type(failed).__name__, "site": site})
        try:
            self.journal.record("body.fault_contained", {
                "boot_id": getattr(self, "boot_id", None), "fault_digest": digest, "error": error, "site": site,
                "state": "HELD" if crash_loop_hold(self.journal) else "PAUSED",
                "inbox_waiting": sorted(p.name for p in self.layout.inbox.glob("*.json")), "at": iso(self.clock()),
                "action": "contained: the file stays in the inbox, unread, and this process reads the files behind "
                          "it; it is tried again after a restart"},
                key=[getattr(self, "boot_id", None), digest])
        except Exception:
            pass   # the skip stands even when the ledger cannot take the record; the heartbeat still shows HELD
        return {"status": "SKIPPED", "file": path.name, "reason": error}

    def _ingest_one(self, path: Path, *, only_kind: str | None = None, revoking=frozenset()) -> dict | None:
        envelope = raw = None
        try:
            raw = _read_inbox_file(path)
            envelope = _parse_inbox(raw)
            if only_kind is not None and (not isinstance(envelope, dict) or envelope.get("kind") != only_kind):
                return None
            outcome = self.apply(envelope, channel="inbox", revoking=revoking)
        except (FounderAuthError, MissionError, ValueError, RecursionError, KeyError, TypeError,
                tribunal.CritiqueError) as exc:
            # the bytes already read: opening the path again could wait on a FIFO renamed over it since the first
            # read, and the BODY_STOP behind it would never be read (re-check of bdfca22d, M1)
            consumed = getattr(exc, "consumed", None)
            # the reason is part of the fact: the same file rejected again for another reason (re-dropped after the
            # state that refused it changed) is a second rejection, not a reused fact identity the ledger refuses
            # (which crashed the body)
            # a refused entry (a link, an oversized file) was never read: it is filed with no content digest
            content = sha256_json(raw.hex()) if raw is not None else None
            key = [path.name, content, sha256_json(f"{type(exc).__name__}: {exc}")]
            # When and which command it refused, by the body's clock: an acceptance of the same command claiming an
            # earlier time is a backdated record (greg.goal_gravity.founder_facts). Recorded once, so a retry after a
            # crash finds the retained refusal instead of a different time.
            if self.journal.retained("command.rejected", key) is None:
                self.journal.record("command.rejected", {
                    "file": path.name, "sha256": content,
                    "reason": f"{type(exc).__name__}: {exc}"[:500], "instruction_status": "data_only",
                    "at": iso(self.clock()),
                    **({"digest": sha256_json(envelope)} if isinstance(envelope, dict) else {}),
                    **({"consumed": consumed} if consumed else {})}, key=key)
            _file_into(path, self.layout.rejected)
            return {"status": "REJECTED", "file": path.name, "reason": str(exc)[:300]}
        try:
            _file_into(path, self.layout.processed)
        except OSError as exc:
            exc.applied = outcome     # the command was accepted and applied; only its file could not be filed
            raise
        return outcome

    def _set_aside(self, path: Path, exc: Exception) -> dict:
        """An inbox file whose ingestion raised while the body is paused or held: kept under inbox/faulted, unread.

        The inbox is read in name order, so one such file failed every turn and kept every later file, a signed
        BODY_RESUME among them, from ever being read: the held body could not be resumed. It is moved aside byte
        for byte (never deleted, never accepted as a command) and recorded once with its digest and error, and the
        turn goes on to the next file. Setting a file aside lifts nothing; only a valid signed command does."""
        try:
            raw = _read_inbox_file(path)      # never waits on a FIFO: one is kept unread, with no digest
        except OSError:
            raw = None
        recorded = {e.payload["kept_as"] for e in self.journal.replay("command.faulted")}
        try:
            # never overwrite a file set aside earlier (nor a link in its place), nor reuse the name of one
            # recorded and since removed; moved first, so a crash before the record loses no bytes
            target = _file_into(path, self.layout.faulted,
                                taken={k.split("/")[-1] for k in recorded if k.startswith("inbox/faulted/")})
            kept_as = f"inbox/faulted/{target.name}"
        except OSError:
            # inbox/faulted cannot take it (missing permission, a file in its place): set it aside in place, out of
            # the *.json read, so it still cannot keep a later signed command from being read
            target = path.with_name(f"{path.name}.{secrets.token_hex(4)}{FAULTED_SUFFIX}")
            path.rename(target)
            kept_as = f"inbox/{target.name}"
        applied = getattr(exc, "applied", None)
        record = {"file": path.name, "kept_as": kept_as,
                  "sha256": sha256_json(raw.hex()) if raw is not None else None,
                  "error": f"{type(exc).__name__}: {exc}"[:500], "boot_id": getattr(self, "boot_id", None),
                  "state": "HELD" if crash_loop_hold(self.journal) else "PAUSED", "at": iso(self.clock()),
                  "instruction_status": "applied" if applied else "data_only",
                  **({"applied": True} if applied else {})}
        self.journal.record("command.faulted", record, key=[kept_as, "faulted"])
        return {"status": "SET_ASIDE", "file": path.name, "kept_as": kept_as, "reason": record["error"][:300],
                **({"applied": applied} if applied else {})}

    # -- lifecycle -----------------------------------------------------------------
    def boot(self, *, main_loop: bool = False) -> dict:
        crashed = unfinished_main_loop_boots(self.journal, self.clock()) if main_loop else []
        boots = self.journal.replay("body.booted")
        stops = {e.payload["boot_id"] for e in self.journal.replay("body.stopped")}
        unfinished = [b.payload["boot_id"] for b in boots if b.payload["boot_id"] not in stops]
        boot_id = "boot-" + secrets.token_hex(8)
        record = {"boot_id": boot_id, "pid": os.getpid(), "at": iso(self.clock()), "version": BODY_VERSION,
                  "body_id": self.config["body_id"], "boot_number": len(boots) + 1,
                  "platform": os.uname().sysname, "ledger_head_at_boot": self.ledger.head}
        if self.ledger.unacknowledged_tail:
            record["ledger_recovery"] = dict(self.ledger.unacknowledged_tail)
        # read before this process overwrites it: bounds the absence since the previous process
        previous = read_heartbeat(self.layout)
        last = presence.previous_heartbeat(previous) if previous is not None else None
        if last is not None:
            record["previous_heartbeat"] = last
        if main_loop:
            record["main_loop"] = True
        self.journal.record("body.booted", record, key=boot_id)
        if unfinished:
            self.journal.record("body.recovered", {"boot_id": boot_id, "previous_unfinished_boots": unfinished,
                                                   "action": "missions reconstructed from retained history; "
                                                             "uncertain dispatches reconcile, never blind-retry"},
                                key=[boot_id, "recovered"])
        if len(crashed) >= CRASH_LOOP_BOOTS and not self.paused():   # a pause in force (yours or a hold) stays
            hold = {"by": BREAKER, "boot_id": boot_id, "unfinished_boots": crashed,
                    "window_seconds": CRASH_LOOP_WINDOW_SECONDS, "at": iso(self.clock()),
                    "why": f"{len(crashed)} main-loop boots in a row ended without a clean stop within "
                           f"{CRASH_LOOP_WINDOW_SECONDS} s; no mission runs until a signed BODY_RESUME",
                    "lifted_by": RESUME_LIFTS}
            self.journal.record("body.paused", hold, key=[boot_id, "crash-loop"])
            record["held"] = hold["why"]
        hold = crash_loop_hold(self.journal)
        if hold is not None:   # one ask per hold; re-derived here, so a crash between the two records loses none
            ask = hold_ask(hold)
            if all(e.payload["request_id"] != ask["request_id"] for e in self.journal.replay("decision.requested")):
                asks.record(self.journal, ask)
        moved = self._notice_move(boot_id)
        if moved is not None:
            record["moved"] = moved["move_id"]
        self.boot_id = boot_id
        return record

    def _notice_move(self, boot_id: str) -> dict | None:
        """Compare the embodiment this boot runs on with the designation in force (S24.A4). A difference is recorded
        once per (designation, observed embodiment) as body.moved with one founder ask; nothing is re-designated,
        paused or revoked here. An open move this boot no longer stands on (the body came back, or moved on again)
        is withdrawn. Re-derived at every boot, so a crash between the move and its ask loses neither."""
        self._settle_redesignated_moves()
        designation = current_designation(self.journal)
        if designation is None:
            return None
        observed = doctor.embodiment()
        designated = designated_embodiment(designation)
        differs = doctor.embodiment_changes(designated, observed)
        now = iso(self.clock())
        current = None
        for move in open_moves(self.journal):
            if (not differs or move["designation_digest"] != designation["command_digest"]
                    or doctor.embodiment_changes(move["observed"], observed)):
                why = ("the body booted on its designated embodiment again" if not differs else
                       "the body booted on yet another embodiment; a newer move asks instead")
                self.journal.record("decision.withdrawn", {
                    "request_id": move["request_id"], "mission_id": None, "why": why,
                    "evidence": {"move_id": move["move_id"], "boot_id": boot_id}, "at": now},
                    key=[move["request_id"], "withdrawn"])
            else:
                current = move
        if not differs:
            return None
        if current is None:
            move_id = "move-" + sha256_json({"designation": designation["command_digest"], "observed": observed,
                                             "boot_id": boot_id})[7:23]
            current = {"move_id": move_id, "request_id": "req-" + move_id, "body_id": self.config["body_id"],
                       "designation_digest": designation["command_digest"], "designated": designated,
                       "observed": observed, "differs": differs, "boot_id": boot_id, "at": now}
            self.journal.record("body.moved", current, key=[move_id])
        if all(e.payload["request_id"] != current["request_id"] for e in self.journal.replay("decision.requested")):
            asks.record(self.journal, move_ask(current))
        return current

    def _redesignate(self, move_id: str, digest: str) -> dict:
        """A founder-signed BODY_DESIGNATE naming one open move: the designation in force moves to the embodiment
        this body runs on now, which must still be the one the move observed (never a remembered one)."""
        move = next((m for m in open_moves(self.journal) if m["move_id"] == move_id), None)
        designation = current_designation(self.journal)
        if move is None or designation is None or move["designation_digest"] != designation["command_digest"]:
            raise MissionError(f"no open body move {move_id} for the designation in force: nothing to re-designate")
        observed = doctor.embodiment()
        if doctor.embodiment_changes(move["observed"], observed):
            raise MissionError("this body no longer runs on the embodiment that move observed; reboot it where it "
                               "is meant to run and answer the newer move")
        record = {"body_id": self.config["body_id"], "platform": os.uname().sysname,
                  "device_class": doctor.device_class(), "embodiment": observed, "purpose": "first_founder_body",
                  "after_move": move_id, "redesignates": designation["command_digest"],
                  "command_digest": digest, "at": iso(self.clock())}
        self.journal.record("body.designated", record, key=[self.config["body_id"], "redesignated", move_id])
        self._settle_redesignated_moves()
        return record

    def _settle_redesignated_moves(self) -> None:
        """Withdraw the ask of every move a re-designation answered and whose withdrawal is not yet recorded: a power
        loss between the re-designation and its withdrawal (open_moves already drops the move, so _notice_move would
        never reach it) must not leave the founder an ask nothing can settle."""
        withdrawn = {e.payload["request_id"] for e in self.journal.replay("decision.withdrawn")}
        answered = {e.payload["after_move"]: e.payload["command_digest"]
                    for e in self.journal.replay("body.designated") if e.payload.get("after_move")}
        for move in (e.payload for e in self.journal.replay("body.moved")):
            if move["move_id"] in answered and move["request_id"] not in withdrawn:
                self.journal.record("decision.withdrawn", {
                    "request_id": move["request_id"], "mission_id": None,
                    "why": "a founder-signed BODY_DESIGNATE re-designated the body after this move",
                    "evidence": {"move_id": move["move_id"], "command_digest": answered[move["move_id"]]},
                    "at": iso(self.clock())}, key=[move["request_id"], "withdrawn"])

    def tick(self) -> dict:
        with self._turn:
            return self._tick()

    def _stop_flag(self) -> bool:
        """STOP as read from inside a running adapter: no inbox read, so no ledger write off the turn. A founder's
        signed BODY_STOP reaches it once a turn has ingested it (a new inbox file wakes the main loop)."""
        return self.stop_requested or self.layout.stop_file.exists()

    def _tick(self) -> dict:
        if self.engine.background is not None:
            self.engine.background.raise_failed()   # a background dispatch's error kills the turn, as it did inline
        now = self.clock()
        commands = self.ingest_inbox()
        self.engine.interrupt_withdrawn(now)   # a cancel or detach that arrived while a worker ran stops it, paused too
        if self.stop_requested:
            return {"commands": commands, "stopped": True}
        # A method grant that expired, ran out of uses or was revoked detaches what it attached before anything is
        # selected (paused or not: it narrows authority); one whose window just opened attaches its methods.
        from greg import method_grant
        method_grant.sweep(self, now)
        # The trail of a device revocation (what it voided, the review a suspected compromise opens), finished here
        # if the body stopped between the revocation and its trail. Paused or not: it is a record, not an action.
        revocation.settle(self.journal, self.engine.book)
        if self.paused():
            hold = crash_loop_hold(self.journal)
            self._heartbeat("HELD" if hold else "PAUSED", [])
            return {"commands": commands, "paused": True, **({"held": hold["why"]} if hold else {})}
        self._drop_withdrawn_model_keys()
        # untrusted observations dropped while the body runs, read before Goal Gravity so a goal they wake is
        # served this tick; reading them is data only and changes what a mission may do in no way
        self.ingest_intake()
        # Goal Gravity first, so an awake goal's pulled observation is stepped in this same tick. Without a
        # founder-signed goal on the ledger it does no work and writes nothing (None).
        from greg import autonomy, disposition, goal_gravity
        autonomy.regress(self.journal, self.engine.book, now)   # failure evidence withdraws a standing approval first
        gravity = goal_gravity.tick(self, now)
        self.engine.cognition_model = models.effective_route_config(self.config.get("models"), self.journal)
        recovered = self.genesis.recover(now)     # quarantined capabilities may earn back eligibility (sandbox)
        summary = self.engine.tick(now, should_stop=self._stop_now)
        if self._stop_now():
            return {"commands": commands, "missions": summary, "stopped": True}
        self._close_out(now)
        from greg import corrections     # a changed, expired or contradicted reading marks what rests on it
        corrections.propagate(self.journal, now)
        from greg.cognition.settlement import reconcile as settle_cognition
        settle_cognition(self.journal)
        improvement.learn(self.journal, self.ledger, now)   # held-out evidence from this tick's briefs
        sop.propose(self.journal)
        disposition.propose(self.journal, now)    # proposals and asks only; the registry changes by founder command
        transport = (anchor.relay_transport(self.egress, self.layout.workspace / ".anchor")
                     if getattr(self, "egress", None) is not None else None)
        anchored = anchor.anchor_once(self.journal, now, transport=transport) if anchor.due(self.journal, now) else None
        result = {"commands": commands, "missions": summary, "anchor": anchored, "recovery": recovered}
        if gravity is not None:
            result["gravity"] = gravity
        return result

    def _close_out(self, now):
        """Record where each closure happened and have it appraised by a separate process.

        A closure that waited for a capability to be attached again is appraised first, before the closures recorded
        since. It is the older closure, and several readers take a mission's latest appraisal on the ledger
        (greg/sop.py verified_appraisals, greg/metrics.py, greg/routing.py): the appraisal of the mission's newest
        closure is the one they should find."""
        self._appraiser_gave_no_verdict = False     # set by a run in this tick that held the loop and gave no verdict
        self._appraise_reattached(now)
        self._appraise_new_closures(now)

    def _appraise_reattached(self, now):
        for mid, closure_event in self._reattached_closures():
            self._appraise_closure(mid, closure_event, now)

    def _appraise_new_closures(self, now):
        """Every closure that has no appraisal yet: each achievement, hold and failure closure, once."""
        contexts = {e.payload["mission_id"] for e in self.journal.replay("mission.closure_context")}
        # an achievement is judged as its own closure: an appraisal of an earlier failure or hold of the same
        # mission (it names that closure_event) never stands in for the appraisal of its success (TXT-R4-1)
        appraised = {e.payload["mission_id"] for e in self.journal.replay("mission.appraised")
                     if not e.payload.get("closure_event")}
        for event in self.journal.replay("mission.achieved"):
            mid = event.payload["mission_id"]
            if mid not in contexts:
                self.journal.record("mission.closure_context", {
                    "mission_id": mid, "boot_id": getattr(self, "boot_id", None), "pid": os.getpid(),
                    "platform": os.uname().sysname, "body_id": self.config["body_id"],
                    "hosted": getattr(self, "boot_id", None) is not None,
                    "device_class": doctor.device_class(),   # informational; never part of founder_body
                    "at": iso(now)}, key=[mid, "context"])
            if mid not in appraised:
                self._appraise_closure(mid, None, now)
        judged = {e.payload.get("closure_event") for e in self.journal.replay("mission.appraised")}
        for event in self.journal.replay("mission.held") + self.journal.replay("mission.unmet"):
            if event.event_id not in judged:
                self._appraise_closure(event.payload["mission_id"], event.event_id, now)

    def _reattached_closures(self) -> list[tuple[str, str | None]]:
        """Closures to appraise again: the latest appraisal ran nothing in the name of a capability that was not
        ATTACHED, and since then the state of one of those capabilities was changed and all of them are ATTACHED now
        (the founder attached what was not run).

        One appraisal per attach, never one per tick: the new appraisal is recorded after the change that caused it,
        so only a later change causes another. An UNAVAILABLE that came from runs without a verdict names no such
        capability and stays final (acceptance H.G7)."""
        latest = {}
        for event in self.journal.replay("mission.appraised"):
            latest[event.payload["mission_id"], event.payload.get("closure_event")] = event
        waiting = {closure: event for closure, event in latest.items() if not_run_by_appraiser(event.payload)}
        if not waiting:
            return []
        position = self.journal.positions("")
        changed_at = {event.payload["capability_id"]: position.get(event.event_id, -1)
                      for event in self.journal.replay("capability.state")}
        due = []
        for closure, event in waiting.items():
            needed, since = list(not_run_by_appraiser(event.payload)), position.get(event.event_id, -1)
            if all(self.registry.state.get(cid) == "ATTACHED" for cid in needed) \
                    and any(changed_at.get(cid, -1) > since for cid in needed):
                due.append(closure)
        return due

    def _appraise_closure(self, mid: str, closure_event: str | None, now):
        """One appraiser run for one closure, recorded; a run that gave no verdict is retried on a later tick.

        The appraiser is a separate process. When it is killed, times out or writes no readable verdict, it judged
        nothing, so nothing is recorded as its verdict (acceptance H.G7): the run is one unavailable attempt and
        the closure is appraised again on the next tick. After APPRAISAL_ATTEMPTS such runs the closure is recorded
        appraised UNAVAILABLE, which is final: it is never VERIFIED and the closure is not appraised again.

        The appraiser's own UNAVAILABLE (``not_run_by_appraiser``: it ran nothing for a capability that is not
        ATTACHED; ``appraised_late``: it appraised too late to refute) is a verdict it gave, not a failed run:
        recorded at once, with no attempt counted."""
        unavailable = [e.payload for e in self.journal.replay("mission.appraisal_unavailable")
                       if e.payload["mission_id"] == mid and e.payload.get("closure_event") == closure_event]
        prior = [u["why"] for u in unavailable]
        # A closure appraised again (after a re-attach) keeps its earlier appraisal: the later one is its own fact.
        earlier = sum(1 for e in self.journal.replay("mission.appraised")
                      if e.payload["mission_id"] == mid and e.payload.get("closure_event") == closure_event)
        again = [earlier] if earlier else []
        if len(prior) >= APPRAISAL_ATTEMPTS:
            # the body died between the last unavailable run and its final record: finish it, run nothing more
            last = unavailable[-1]
            self.journal.record("mission.appraised", {
                "mission_id": mid, "head": last["head"], "verdict": "UNAVAILABLE", "checks": {},
                "findings": prior, "appraiser": "separate process", "attempts": len(prior),
                **({"closure_event": closure_event} if closure_event else {})},
                key=[mid, "appraised", closure_event or last["head"], *again])
            return
        if getattr(self, "_appraiser_gave_no_verdict", False):
            return                                  # a run in this tick held the loop and gave no verdict
        if unavailable and now < _appraisal_retry_due(unavailable[-1]):
            return                                  # the failed run's back-off has not elapsed
        started = self.monotonic()
        verdict = self.appraise(mid, closure_event=closure_event)
        key = [mid, "appraised", closure_event or verdict["head"], *again]
        if appraiser_answered(verdict):
            self.journal.record("mission.appraised", verdict, key=key)
            return
        if self.monotonic() - started >= APPRAISAL_HELD_SECONDS:
            self._appraiser_gave_no_verdict = True
        attempt, why = len(prior) + 1, verdict["findings"][0]
        self.journal.record("mission.appraisal_unavailable", {
            "mission_id": mid, **({"closure_event": closure_event} if closure_event else {}), "attempt": attempt,
            "of": APPRAISAL_ATTEMPTS, "head": verdict["head"], "why": why, "boot_id": getattr(self, "boot_id", None),
            "at": iso(now)}, key=[mid, closure_event, "appraisal_unavailable", attempt])
        if attempt >= APPRAISAL_ATTEMPTS:
            self.journal.record("mission.appraised", {**verdict, "attempts": attempt, "findings": prior + [why]},
                                key=key)

    def appraisal_request(self, mission_id: str, *, closure_event: str | None = None) -> dict:
        """What the separate appraiser re-derives from: the head, the scope, and the postures the original ran in
        (worker confinement, confined egress), so a re-run is exactly as confined as the original."""
        request = {"ledger": str(self.layout.ledger), "constitution": self.compiled.constitution_hash,
                   "head": self.ledger.head, "mission_id": mission_id, "read_roots": self.config["read_roots"],
                   "deliver_root": str(self.deliver_root),
                   "artifact_root": str(self.layout.artifacts),
                   "workspace": str(self.layout.workspace / mission_id.replace(":", "_")),
                   "worker_confinement": confinement_mode(self.config.get("worker_confinement")),
                   "confined_egress": bool(self.config.get("confined_egress"))}
        if closure_event:
            request["closure_event"] = closure_event
        return request

    def appraise(self, mission_id: str, *, closure_event: str | None = None) -> dict:
        import subprocess
        import sys
        request = self.appraisal_request(mission_id, closure_event=closure_event)
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONPATH": os.pathsep.join([str(KERNEL_ROOT)] + [p for p in sys.path if "-packages" in p])}
        def unavailable(why: str) -> dict:   # the appraiser judged nothing: not a verdict (see _appraise_closure)
            return {"mission_id": mission_id, "head": request["head"], "verdict": "UNAVAILABLE",
                    "checks": {}, "findings": [why[:600]], "appraiser": "separate process",
                    **({"closure_event": closure_event} if closure_event else {})}
        try:
            child = subprocess.run([sys.executable, "-m", "greg.appraisal"], input=json.dumps(request),
                                   capture_output=True, text=True, timeout=APPRAISAL_TIMEOUT_SECONDS, env=env,
                                   cwd=KERNEL_ROOT)
        except subprocess.TimeoutExpired as exc:   # subprocess.run killed it; a hung appraiser never crashes the body
            return unavailable(f"the appraiser gave no verdict within {exc.timeout:g} s and was killed")
        if child.returncode:
            return unavailable(f"the appraiser exited {child.returncode} without a verdict: {child.stderr[-500:]}")
        try:
            verdict = json.loads(child.stdout)
        except ValueError:
            return unavailable("the appraiser exited 0 without a readable verdict")
        if not appraiser_answered(verdict):
            return unavailable("the appraiser exited 0 without a readable verdict")
        return verdict

    def next_wake(self, tick_seconds: float) -> float:
        """Seconds until the next turn: a full tick, or sooner when a mission the next tick steps is due.

        Only a mission the engine will step pulls the wake forward. A paused or held body steps none, and a
        LIFECYCLE-paused or blocked mission is not stepped toward its observation (MissionEngine._step returns
        before it schedules one), so its past next_observe_at stays past: counted as due, it turned the loop
        every 0.05 s, running the whole tick and sampling telemetry about once a second."""
        if self.paused():
            return tick_seconds
        now = self.clock()
        horizon = now + timedelta(seconds=tick_seconds)
        for m in self.engine.book.missions.values():
            if m.next_observe_at and m.status not in ("ACHIEVED", "ABANDONED", "SUPERSEDED") and not m.blocker \
                    and not m.paused:
                at = datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00"))
                horizon = min(horizon, max(at, now))
        return max(0.05, (horizon - now).total_seconds())

    def _contained(self, work, *args, locked: bool = False):
        """One piece of the work a paused or held body still does each turn (read its inbox, note a gap).

        A failure there would otherwise kill every restart with no further signal (a held body exists because
        restarts did not help). While the body is paused or held it is recorded once per boot and failure site,
        and the body stays up, observable and reading its inbox; None is returned. A body that is not paused
        fails as before: the process dies, the supervisor restarts it and the breaker counts the boot."""
        try:
            return work(*args)
        except Exception as exc:
            # A background dispatch's error is never contained: it kills the process, as an inline one did.
            if getattr(exc, "greg_background_dispatch", False):
                raise
            if locked:
                return self._contain(exc)
            with self._turn:   # paused() and the record below read and write the ledger: they take the turn
                return self._contain(exc)

    def _contain(self, exc):
        if not self.paused():
            raise exc
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)
        site = f"{Path(frames[-1].filename).name}:{frames[-1].lineno} {frames[-1].name}" if frames else "unknown"
        digest = sha256_json({"error": type(exc).__name__, "site": site})
        if all(e.payload["boot_id"] != self.boot_id or e.payload["fault_digest"] != digest
               for e in self.journal.replay("body.fault_contained")):
            self.journal.record("body.fault_contained", {
                "boot_id": self.boot_id, "fault_digest": digest, "error": f"{type(exc).__name__}: {exc}"[:500],
                "site": site, "state": "HELD" if crash_loop_hold(self.journal) else "PAUSED",
                "inbox_waiting": sorted(p.name for p in self.layout.inbox.glob("*.json")),
                "at": iso(self.clock()), "action": "contained: the paused body stays up, observable and "
                                                   "reading its inbox; recorded once per boot and site"},
                key=[self.boot_id, digest])
        return None

    def _working(self) -> list:
        """The missions whose dispatch runs off the turn, for a turn that stepped none (paused or held)."""
        background = self.engine.background if self.engine is not None else None
        if background is None:
            return []
        builds = getattr(self.engine, "builds", None)
        running = dict(background.running)
        for entry in (builds.unfinished() if builds is not None else []):
            running.setdefault(entry["mission_id"], builds.busy(entry["mission_id"]) or {})
        return [{"mission_id": mid, "state": "WORKING", "action": entry.get("action_id"),
                 "attempt": entry.get("attempt"), "since": iso(entry["since"]) if entry.get("since") else None}
                for mid, entry in sorted(running.items())]

    def _heartbeat(self, state: str, summary: list):
        data = {"pid": os.getpid(), "boot_id": getattr(self, "boot_id", None), "at": iso(self.clock()),
                "state": state, "ledger_head": self.ledger.head, "missions": summary}
        tmp = self.layout.heartbeat.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, default=str))
        tmp.replace(self.layout.heartbeat)

    def _open_or_stand_by(self) -> bool:
        """Open as the one writer, or stand by until the process holding the writer is gone.

        A supervisor that is killed (SIGKILL, OOM) does not take its Body with it: the orphan keeps running and keeps
        the ledger's writer lock. The supervisor started again then starts another `greg run` on the same home. That
        process used to exit at once on WriterConflict, so supervisord backed off and, after startretries, left the
        program FATAL (systemd and launchd loop on the same traceback); when the orphan later died nothing restarted
        the Body. Standing by keeps one writer, writes nothing, and boots the moment the lock is free: the boot then
        records body.recovered for the orphan's unfinished boot and reconciles its uncertain dispatches, never
        blind-retrying them. A STOP file or SIGTERM ends the wait with exit 0 (nothing was opened, nothing recorded).
        """
        announced = False
        while True:
            try:
                self.open()
                return True
            except WriterConflict:
                pass
            if self.stop_requested or self.layout.stop_file.exists():
                return False
            if not announced:
                print(f"greg: another process holds the ledger writer of {self.layout.home}; standing by to take "
                      f"over (retrying every {STANDBY_POLL_SECONDS:g} s; STOP or SIGTERM ends the wait)",
                      file=sys.stderr, flush=True)
                announced = True
            deadline = time.monotonic() + STANDBY_POLL_SECONDS
            while time.monotonic() < deadline and not self.stop_requested and not self.layout.stop_file.exists():
                time.sleep(0.1)

    def run(self, *, tick_seconds: float = 30.0, max_ticks: int | None = None,
            telemetry_every: int = 20) -> int:
        """Main loop. Returns the process exit code for the supervisor."""
        def on_signal(signum, frame):
            self.stop_requested = True
        if threading.current_thread() is threading.main_thread():  # embedded hosts keep their own handlers
            signal.signal(signal.SIGTERM, on_signal)
            signal.signal(signal.SIGINT, on_signal)
        reason = "unknown"
        if not self._open_or_stand_by():
            return 0
        try:
            self.boot(main_loop=True)
            # The main loop runs a long adapter (a worker) off its turn: one worker no longer freezes every other
            # mission, the inbox and the heartbeat (directive section 38, S38-A). tick() callers outside the main
            # loop keep dispatching inline.
            from greg.background import Background, OffTurnBuilds
            self.engine.background = Background(self._turn, clock=self.clock, stop_check=self._stop_flag)
            # A Genesis builder call (a coding agent, up to its timeout) leaves the turn the same way.
            self.engine.builds = OffTurnBuilds(clock=self.clock)
            ticks = active = 0
            last_seen = None
            while True:
                if self.layout.stop_file.exists():
                    reason = "local STOP file"
                    break
                waiting = self._dropped()   # one still here after this turn wakes nothing
                seen = (self.clock(), self.monotonic())
                if last_seen is not None:
                    with self._turn:
                        self._contained(presence.note_gap, self.journal, self.boot_id, last_seen, seen,
                                        locked=True)
                last_seen = seen
                result = self._contained(self.tick)
                if result is None:                # a paused body's turn failed, contained: it is still paused
                    hold = crash_loop_hold(self.journal)
                    result = {"paused": True, **({"held": hold["why"]} if hold else {})}
                if self.stop_requested:
                    reason = "founder BODY_STOP or signal"
                    break
                ticks += 1
                idle = bool(result.get("paused"))  # paused or held: no mission steps, so nothing is measured or due
                if not idle:
                    active += 1
                    if active % telemetry_every == 1:
                        with self._turn:
                            compute.record_telemetry(self.journal, self.layout.home)
                            compute.recommend(self.journal)
                            bottlenecks.recommend(self.journal, now=self.clock())
                            kill_conditions.watch(self.journal, now=self.clock())
                            presence.recommend(self.journal, now=self.clock(),
                                               platform_hint="chromeos" if doctor.is_crostini() else None)
                with self._turn:
                    self._heartbeat("HELD" if result.get("held") else "PAUSED" if result.get("paused") else "RUNNING",
                                    result.get("missions") or self._working())
                if max_ticks is not None and ticks >= max_ticks:
                    reason = "max_ticks reached"
                    break
                # A paused or held body, or a paused mission, serves no due observation, so it waits a full tick
                # instead of spinning on one (next_wake); a new inbox file (a signed resume, say), a new intake
                # item or a stop wakes the body sooner.
                with self._turn:        # next_wake reads the mission book and the journal
                    wake = self.next_wake(tick_seconds)
                deadline = time.monotonic() + wake
                while time.monotonic() < deadline and not self.stop_requested:
                    if self.layout.stop_file.exists() or self._dropped() - waiting:
                        break
                    time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
            # Every running dispatch records its outcome before the body says it stopped. A STOP has reached each
            # adapter through _stop_flag (the worker is terminated and recorded UNCERTAIN, as inline); a body that
            # ends for another reason lets its workers finish, as an inline turn did.
            unfinished = (self.engine.background.shutdown(STOP_JOIN_SECONDS) if self._stop_flag()
                          else self.engine.background.join())
            # A Genesis builder call still running is not waited for: its reservation stands (H.G7) and the
            # restart charges it until it is reconciled; the stop record names it.
            builds_left = self.engine.builds.unfinished() if getattr(self.engine, "builds", None) else []
            with self._turn:
                self.engine.background.raise_failed()
                self.journal.record("body.stopped", {"boot_id": self.boot_id, "reason": reason,
                                                     "at": iso(self.clock()), "ledger_head": self.ledger.head,
                                                     **({"dispatches_unfinished": unfinished} if unfinished else {}),
                                                     **({"builds_unfinished": builds_left} if builds_left else {})},
                                    key=[self.boot_id, "stopped"])
                self._heartbeat("STOPPED", [])
                # Sealed in the same critical section. A dispatch named unfinished above may be waiting for the
                # turn; it must not get it between this block and close() and write after body.stopped. Its writes
                # now fail on the closed ledger, and the restart reconciles it from its write-ahead intent.
                self.ledger.close()
                self.ledger = None
            return 0
        finally:
            self.close()


@contextmanager
def observe(home: str | Path, *, actor: str = "spiffe://uniimente.internal/greg/observer"):
    """Read-only view of retained history, safe while the body runs.

    Never takes the writer lock. A line the body is still writing (or one torn by
    a crash) was never acknowledged and is left out rather than failing the read.
    """
    layout = Layout(home)
    config = layout.read_config()
    ledger = EvidenceLedger(config["constitution_hash"], str(layout.ledger), read_only=True, tail="ignore")
    try:
        yield Journal(EventSpine(ledger), actor=actor)
    finally:
        ledger.close()


INTAKE_PER_TICK = 32                 # a flood of drops cannot starve a tick; the rest wait for the next ones
INTAKE_MAX_BYTES = 64 * 1024         # one item; the data plane retains its first MAX_RETAINED characters


def _read_intake(path: Path) -> tuple[bytes | None, str | None]:
    """The bytes of one dropped item, or why it is refused unread: never a link, a FIFO or a device."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        return None, f"unreadable: {type(exc).__name__}"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None, "not a regular file"
        if info.st_size > INTAKE_MAX_BYTES:
            return None, f"larger than {INTAKE_MAX_BYTES} bytes"
        raw = os.read(fd, INTAKE_MAX_BYTES + 1)
        return (raw, None) if len(raw) <= INTAKE_MAX_BYTES else (None, f"larger than {INTAKE_MAX_BYTES} bytes")
    finally:
        os.close(fd)


def _intake_shape(item) -> str | None:
    if not isinstance(item, dict) or set(item) != {"source", "channel", "content"}:
        return "not one {source, channel, content} item"
    if not all(isinstance(item[k], str) for k in item) or not item["source"].strip() or not item["channel"].strip():
        return "source, channel and content must be text, source and channel non-empty"
    return None


NAME_MAX = 255     # bytes in one file name (Linux, macOS)


def _fresh_name(name: str) -> str:
    """``name`` with a random tag before its suffix, its stem cut so the result fits NAME_MAX bytes: a second entry
    of a 250-byte name raised ENAMETOOLONG out of the filing (re-check of 02efc535, finding 4)."""
    stem, dot, suffix = name.rpartition(".")
    if not dot:
        stem, suffix = name, ""
    suffix = f".{suffix}" if dot else ""
    tag = f".{secrets.token_hex(4)}"
    # bytes as the file system has them: a name that is not UTF-8 reaches Python with lone surrogates, and a strict
    # str.encode() raised UnicodeEncodeError out of the filing (re-check of 37a8e43c)
    room = NAME_MAX - len(os.fsencode(tag + suffix))
    raw = os.fsencode(stem)
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        cut = os.fsdecode(raw[:max(room, 1)])     # bytes the file system already has as they are
    else:
        # a valid UTF-8 name is cut at a character boundary: surrogateescape round-trips a dangling byte, so a byte
        # cut kept half a character and filed a name APFS refuses (re-check of e030a628, M1)
        cut = raw[:max(room, 1)].decode("utf-8", "ignore")
    return f"{cut or 'entry'}{tag}{suffix}"


def _file_into(path: Path, folder: Path, *, taken=frozenset()) -> Path:
    """Move one inbox or intake entry into ``folder`` under its own name, or a fresh one when anything (a link
    included) already has that name, and return where it went.

    ``folder`` is opened once, without following a link, and both the name check and the rename are made relative
    to that descriptor, so the folder cannot be swapped for a link between them (re-check of 02efc535, finding 3:
    a thread exchanging inbox/rejected with a link won the race in about 365 tries). ``os.rename`` never follows a
    link at the destination. ``shutil.move`` into ``folder / name`` followed a link to a directory there and wrote
    the entry inside it, so a refused link filed under inbox/rejected/ let the next rejection of the same name write
    a file of the sender's choosing in any directory the body can write (re-check of 9a14b8a5, finding 1)."""
    folder.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        name = path.name
        while name in taken or _exists_at(fd, name):
            name = _fresh_name(path.name)
        os.rename(path, name, dst_dir_fd=fd)
    finally:
        os.close(fd)
    return folder / name


def _exists_at(dir_fd: int, name: str) -> bool:
    try:
        os.lstat(name, dir_fd=dir_fd)
    except FileNotFoundError:
        return False
    return True


def _move(path: Path, folder: Path):
    _file_into(path, folder)


def drop_intake(home: str | Path, *, source: str, content: str, channel: str) -> Path:
    """Hand one untrusted item to the body, running or stopped: it is read on the next tick (Body.ingest_intake).
    This writes data only. Nothing in intake/ can become a command."""
    layout = Layout(home)
    if not layout.config.exists():
        raise BodyError(f"no body at {layout.home}")
    layout.intake.mkdir(mode=0o700, exist_ok=True)
    data = json.dumps({"source": source, "channel": channel, "content": content}).encode()
    if len(data) > INTAKE_MAX_BYTES:
        raise BodyError(f"an intake item holds at most {INTAKE_MAX_BYTES} bytes")
    target = layout.intake / f"{iso(utcnow()).replace(':', '')}-{secrets.token_hex(4)}.json"
    temporary = target.with_suffix(".tmp")       # not *.json: the body never reads a half-written item
    temporary.write_bytes(data)
    temporary.replace(target)
    return target


def arrival_name(at: datetime) -> str:
    """The start of an inbox file's name for a delegated device's command: when it reached the inbox, by this machine's
    clock, in a fixed width.

    The body applies its inbox in file-name order. Until 2026-11-13 every name started with the signer's own
    ``issued_at``, which a delegated device sets itself (from seven days back to five minutes ahead), so a device chose
    its place against the founder's commands: a forward-dated BODY_RESUME was applied after the founder's later
    BODY_PAUSE, and a backdated approving DECISION before the founder's earlier reject (re-check of 8f72ceff, N2).
    A device cannot choose when it arrives. Microseconds, always written, keep names of one second in order as text."""
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H%M%S.%fZ")


def inbox_stamp(issued_at: str) -> str:
    """The same prefix from a signed ``issued_at``, for commands the founder key signed: they are applied in the order
    the founder signed them, however they arrived. ``stamp`` drops the fraction at microsecond 0, so raw stamps sort a
    whole-second command after one signed half a second later (review of #221, G4-a).
    A device's command is never named this way (``arrival_name``)."""
    from greg.founder import instant
    return arrival_name(instant(issued_at))


def send_signed(home: str | Path, key, kind: str, body: dict, *, ttl: timedelta = timedelta(hours=24)) -> Path:
    """Sign one founder command and drop it into the body inbox (any interface, then close)."""
    from greg.founder import sign_command
    layout = Layout(home)
    config = layout.read_config()
    envelope = sign_command(key, kind, body, body_id=config["body_id"], ttl=ttl)
    target = layout.inbox / f"{inbox_stamp(envelope['issued_at'])}-{kind.lower()}-{envelope['nonce'][:8]}.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(envelope, indent=1))
    temporary.replace(target)
    return target


def inbox_digests(layout: "Layout") -> set[str]:
    """Digests of the signed commands still waiting in the inbox: an answer row citing one is the founder's own
    answer being applied, not an unsigned one."""
    out = set()
    for path in layout.inbox.glob("*.json"):
        try:
            out.add(sha256_json(_parse_inbox(_read_inbox_file(path))))   # never waits on a FIFO (re-check, M2)
        except (OSError, ValueError):
            continue
    return out


def morning_projection(home: str | Path) -> dict:
    """The morning report from a read-only view; works while the body runs."""
    from types import SimpleNamespace
    from greg.missions import MissionBook
    layout = Layout(home)
    heartbeat = read_heartbeat(layout)
    with observe(home, actor="spiffe://uniimente.internal/greg/morning-reader") as journal:
        return tribunal.morning_report(journal, SimpleNamespace(book=MissionBook(journal)), heartbeat=heartbeat,
                                       pending=inbox_digests(layout))


def _attach_waiting(journal, achieved: set) -> list[dict]:
    """Verified capabilities Genesis is waiting for the founder to attach, whatever the ask's answer.

    Ported from #168 (``8531595``). An Approve on a capability ask only records an answer (greg/asks.py);
    attaching is its own signed command. Derived from the ledger, so a mission stays unblockable from the console
    after an answer given there or on the phone (which can never attach)."""
    mission_of = {e.payload["deficit_id"]: e.payload.get("mission_id") for e in journal.replay("deficit.opened")}
    # a mission the founder ended (abandoned or superseded) waits for nothing, as an achieved one does not
    achieved = set(achieved) | {e.payload["mission_id"] for e in journal.replay("mission.lifecycle")
                                if e.payload.get("state") in ("ABANDONED", "SUPERSEDED")}
    resolved = {e.payload["deficit_id"] for e in journal.replay("deficit.resolved")}
    latest = {}
    for e in journal.replay("capability.state"):
        latest[e.payload["capability_id"]] = e.payload["state"]
    waiting = {}
    for e in journal.replay("deficit.awaiting_attach"):
        p = e.payload
        mission_id = mission_of.get(p["deficit_id"])
        if p["deficit_id"] in resolved or mission_id in achieved or latest.get(p["capability_id"]) in (
                "ATTACHED", "QUARANTINED", "DETACHED"):
            continue
        waiting[(p["deficit_id"], p["capability_id"])] = {"deficit_id": p["deficit_id"],
                                                          "capability_id": p["capability_id"],
                                                          "mission_id": mission_id, "why": p.get("why")}
    return list(waiting.values())


UNACKNOWLEDGED_TAIL = ("history ends with a record that is not complete: one being written now, or one a crash tore "
                       "(the body sets it aside when it next starts); left out of everything shown here, and until it "
                       "is complete greg serve refuses device keys")


def status(home: str | Path) -> dict:
    """Read-only projection for the founder; safe while the body runs."""
    layout = Layout(home)
    config = layout.read_config()
    ledger = EvidenceLedger(config["constitution_hash"], str(layout.ledger), read_only=True, tail="ignore") \
        if layout.ledger.exists() else None
    heartbeat = read_heartbeat(layout)
    if ledger is None:
        return {"body_id": config["body_id"], "state": "NEVER_STARTED", "heartbeat": heartbeat}
    try:
        spine = EventSpine(ledger)
        journal = Journal(spine, actor="spiffe://uniimente.internal/greg/status-reader")
        registered = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
        achieved = {e.payload["mission_id"] for e in journal.replay("mission.achieved")}
        from greg.missions import MissionBook
        book = MissionBook(journal)
        requests = asks.open_requests(journal.replay("decision.") + journal.replay("mission.achieved")
                                      + journal.replay("mission.lifecycle"), counted=book.answers,
                                      uncounted=book.unverified, pending=inbox_digests(layout))
        founder = list(founder_keys(journal))     # rotation honored: only the currently enrolled keys
        boots = journal.replay("body.booted")
        # The same states the body uses: catalog initial state, then every recorded transition.
        from greg.cognition.catalog import initial_state
        registry = CapabilityRegistry()
        for manifest, adapter in BUILTINS.values():
            registry.register(manifest, adapter, state=initial_state(manifest.capability_id))
        for event in journal.replay("capability.state"):
            if event.payload["capability_id"] in registry.manifests:
                registry.set_state(event.payload["capability_id"], event.payload["state"])
        ok, chain = ledger.verify_chain()
        from greg.missions import MissionBook, active_constraint
        book = MissionBook(journal)
        paused = body_pauses(journal, pause_file=layout.pause_file.exists())
        missions = [{"mission_id": mid, "intended_effect": spec["intended_effect"],
                     "closure": spec["closure"]["kind"], "achieved": mid in achieved,
                     "active_constraint": active_constraint(book.missions[mid], book, body_paused=paused)
                     if mid in book.missions else None}
                    for mid, spec in registered.items()]
        from greg import goal_gravity
        return {
            "body_id": config["body_id"], "version": config["version"],
            "background": heartbeat, "boots": len(boots),
            "security": {"founder_keys_enrolled": founder, "chain_verified": ok, "chain": chain,
                         # History read here ends with a line that was never completed: one the body is writing
                         # now, or one torn by a crash (the body sets it aside on its next start). Until it is
                         # complete greg serve refuses every device key: that line may be its revocation.
                         "unacknowledged_tail": ledger.unacknowledged_tail and {
                             **ledger.unacknowledged_tail, "meaning": UNACKNOWLEDGED_TAIL},
                         "devices": [{k: d[k] for k in ("device_key_id", "label", "kinds", "expires_at")}
                                     for d in device_delegations(journal).values()],
                         # what each revocation voided, and the review a suspected compromise opened
                         "device_revocations": revocation.summary(journal, book),
                         "stop_file_present": layout.stop_file.exists(),
                         "pause_file_present": layout.pause_file.exists(),
                         "crash_loop_hold": (crash_loop_hold(journal) or {}).get("why"),
                         "contained_faults": contained_faults(journal, layout)},
            # Missions and persistent goals are different objects: missions under "missions" (and under
            # "goals", the legacy key older phone/Mac clients read), founder-signed Goal Gravity goals under
            # "gravity". Neither key is ambiguous once "keys" is read.
            "missions": missions,
            "goals": missions,
            "keys": {"missions": "founder-signed MISSION commands (one light cone each)",
                     "goals": "legacy alias of 'missions' for older clients; these are missions, not Goal "
                              "Gravity goals",
                     "gravity": "persistent Goal Gravity goals (founder-signed GOAL commands bound to missions)"},
            "gravity": goal_gravity.status_summary(journal),
            "decisions_required": [asks.surface(r) for r in requests],
            "attach_waiting": _attach_waiting(journal, achieved),
            "capabilities": registry.inventory(), "permissions": {"read_roots": config["read_roots"]},
            "compute": compute.sample(layout.home),
            "secret_handles": SecretBroker(layout.secrets).names(),
            "refused_model_keys": __import__("greg.model_keys", fromlist=["summary"]).summary(
                journal, SecretBroker(layout.secrets)),
            "external_items_quarantined": sum(1 for e in journal.replay("external.ingested")
                                              if e.payload["quarantined"]),
            "single_bottleneck_metric": metrics.vepmc(journal),
            "founder_tier": metrics.tier_status(journal, founder),
            "external_anchor": anchor.summary(journal),
            "egress": _egress_summary(layout.home, config),
            "presence": presence.summary(journal, now=utcnow(), since=utcnow() - presence.REVIEW_WINDOW,
                                         heartbeat=heartbeat),
            "designation": [e.payload for e in journal.replay("body.designated")],
            # S24.A4: what the designation in force was signed on, and the moves still waiting on the founder
            "embodiment": {"designated": (designated_embodiment(current_designation(journal))
                                          if current_designation(journal) else None),
                           "moves_awaiting_redesignation": open_moves(journal)},
            "developmental_position": _path_summary(journal),
            "cognition": {
                "receipts": [{k: e.payload[k] for k in
                    ("receipt_id", "mission_id", "problem_id", "answered", "outcome", "next_step", "claims", "elapsed_ms", "cost_limits")}
                    for e in journal.replay("cognition.receipt")],
                "outcomes": __import__('greg.routing', fromlist=['cognitive_knowledge']).cognitive_knowledge(journal),
                "scope": "conditional computation; no external acceptance or authority",
            },
        }
    finally:
        ledger.close()


def _egress_summary(home: Path, config: dict) -> dict:
    """#26 as the founder sees it: is the network confined, and what has the relay decided (read-only)."""
    if not config.get("confined_egress"):
        return {"confined": False, "why": "this body was created without confined egress (greg init --confined-egress)"}
    from foundry.systems.segmentation import Journal as EgressJournal
    journal = EgressJournal(Path(home) / "egress-journal.jsonl")
    check = journal.verify()                     # a damaged row is reported as a broken chain, never a crash
    rows = [] if check.get("malformed") else journal.read()
    return {"confined": True, "decisions": len(rows), "denied": sum(1 for r in rows if r.get("verdict") == "DENIED"),
            "chain_intact": check["intact"], **({"broken_at": check["broken_at"]} if "broken_at" in check else {}),
            "scope": "every mission-path connection crosses the relay or has no network"}


def _path_summary(journal: Journal) -> dict:
    from greg import path as devpath
    where = devpath.position(journal)
    active = where["active"] or {}
    return {"achieved": where["achieved"], "active": active.get("id"), "title": active.get("title"),
            "gate": active.get("gate"), "measurement": active.get("measurement"),
            "next": (where["next"] or {}).get("id"), "pull_forward_seams": where["pull_forward_seams"],
            "met_ahead": [n["id"] for n in where["met_ahead"]]}


def ingest_external(home: str | Path, *, source: str, content: str, channel: str) -> dict:
    """Local intake of untrusted content (e.g. community replies) while the body is stopped."""
    with Body(home) as body:
        return dataplane.ingest(body.journal, source=source, content=content, channel=channel)
