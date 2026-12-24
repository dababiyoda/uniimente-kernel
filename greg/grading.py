"""Founder Grading Desk backed solely by ``greg.journal.Journal`` (WO-0009).

Dry-run artifacts wait in the journal as ``grading.item`` events. Alfonso's
verdicts (``approve``, ``approve_with_edits``, ``reject``) are appended as
``grading.graded`` events; independent Quality Critic predictions are stored
separately as ``grading.critic_scored`` events and never substitute for a
founder verdict. No SQLite database or secondary file is created.

Safety invariants:
* Anti-self-grading: neither the artifact producer, nor ``uniimente`` (folded
  against homoglyphs/invisible code points), nor a URI identity may grade or
  critic-score its own work; a recorded critic actor may not substitute as the
  founder grader for the same item.
* Deterministic quality scoring: ``quality_score`` is derived strictly from
  ``VERDICT_SCORES[verdict]`` so a reject can never carry an inflated score.
* Drift triggers immediate demotion, checked after every signed grade and on
  every tick (``settle``): a founder reject, rolling quality below
  the floor, held-out critic false approvals, or held-out disagreement emits
  ``grading.drift_detected`` and demotes the tuple back to ``SHADOW`` (``A0``),
  withdrawing matching standing unpaid approvals when ``book`` is provided.
* A stage is a label (greg/autonomy.py): no grade here, good or bad, changes what
  the Consequence Gate allows. Connecting the two is a founder decision.
"""
from __future__ import annotations

import json
import math

from greg.journal import Journal, fact_id, iso
from provenance.ledger import sha256_json

VERDICTS = ("approve", "approve_with_edits", "reject")
VERDICT_SCORES = {"approve": 1.0, "approve_with_edits": 0.7, "reject": 0.0}
DEFAULT_QUALITY_FLOOR = 0.85
DEFAULT_CRITIC_AGREEMENT_FLOOR = 0.80
DEFAULT_WINDOW = 10
DEFAULT_MIN_HELD_OUT = 5

ITEM_EVENT = "grading.item"
GRADED_EVENT = "grading.graded"
CRITIC_EVENT = "grading.critic_scored"
DRIFT_EVENT = "grading.drift_detected"
SETTLE_SKIP_EVENT = "grading.settle_skipped"

APPROVE_WITH_EDITS_PREFIX = "approve_with_edits: "
_MAX_SUMMARY = 4000
_MAX_REASON = 1000
_MAX_EDITS = 2000
MAX_EDIT_TEXT_LEN = _MAX_EDITS + _MAX_REASON + 200
_EDIT_PREFIX = APPROVE_WITH_EDITS_PREFIX


def _folded_words(text: str) -> list[str]:
    from greg import autonomy as _mod
    return _mod._folded_words(text)


def _same_actor(first: str, second: str) -> bool:
    wa = _folded_words(first)
    wb = _folded_words(second)
    if not wa or not wb:
        return False
    if "".join(wa) == "".join(wb):
        return True
    if any(wb[i:i + len(wa)] == wa for i in range(len(wb) - len(wa) + 1)):
        return True
    return any(wa[i:i + len(wb)] == wb for i in range(len(wa) - len(wb) + 1))


def _validate_actor(label: str, value) -> str:
    from greg import autonomy as _mod
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
        raise ValueError(f"{label} must be a non-empty string (<= 200 chars)")
    words = _folded_words(value)
    if not words:
        raise ValueError(f"{label} must contain letters or digits")
    if "uniimente" in "".join(words):
        raise ValueError(f"{label} may not be UNIIMENTE; self-grading is refused")
    if _mod._is_uri(value):
        raise ValueError(f"{label} may not be a workload URI identity")
    return value.strip()


def _validate_edits(edits) -> None:
    if edits is None:
        return
    if isinstance(edits, str):
        if len(edits) > _MAX_EDITS:
            raise ValueError(f"edits string exceeds {_MAX_EDITS} chars")
    elif isinstance(edits, dict):
        encoded = json.dumps(edits, allow_nan=False, ensure_ascii=False)
        if len(encoded) > _MAX_EDITS:
            raise ValueError(f"edits mapping exceeds {_MAX_EDITS} serialized chars")
    else:
        raise ValueError("edits must be a string, mapping or None")


def _reject_non_finite_json(token: str):
    raise ValueError(f"non-finite JSON constant {token!r} is not allowed")


def _validate_grader_for_item(journal: Journal, item_payload: dict, actor) -> str:
    grader = _validate_actor("actor", actor)
    if _same_actor(grader, item_payload["producer_actor"]):
        raise ValueError("producer may not grade its own artifact")
    for c_actor in _item_critic_actors(journal, item_payload["item_id"], item_payload):
        if _same_actor(grader, c_actor):
            raise ValueError("critic_actor may not substitute as the founder grader")
    return grader


MIN_QUALITY_FLOOR = 0.50


def _validate_score(name: str, value) -> float:
    from greg import autonomy as _mod
    return _mod._unit_float(name, value)


def _validate_quality_floor(value) -> float:
    floor = _validate_score("quality_floor", value)
    if floor < MIN_QUALITY_FLOOR:
        raise ValueError(f"quality_floor must be in [{MIN_QUALITY_FLOOR:.2f}, 1.0]")
    return floor


def _validate_digest(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128 or any(c.isspace() for c in value):
        raise ValueError("artifact_sha256 must be a non-empty digest string without whitespace")
    return value.strip()


def _find_item_event(journal: Journal, item_id: str):
    if not isinstance(item_id, str) or not item_id.strip():
        return None
    for event in journal.replay(ITEM_EVENT):
        if event.payload.get("item_id") == item_id:
            return event
    return None


def _has_explicit_organ_producer(item_payload: dict) -> bool:
    from greg import autonomy as _mod
    prod = item_payload.get("producer_actor")
    if not isinstance(prod, str):
        return False
    stripped = prod.strip()
    return stripped.lower().startswith("organ:") and bool(_mod.organ_name(stripped))


def _item_producer_organ(item_payload: dict) -> str:
    """Return the normalized organ name derived from the real ``organ:`` producer when present, else reported ``organ``."""
    from greg import autonomy as _mod
    if _has_explicit_organ_producer(item_payload):
        return _mod.organ_name(item_payload.get("producer_actor"))
    return _mod.organ_name(item_payload.get("organ"))


def _item_critic_actors(journal: Journal, item_id: str, item_payload: dict) -> list[str]:
    actors = []
    initial = item_payload.get("critic_actor")
    if isinstance(initial, str) and initial.strip():
        actors.append(initial.strip())
    for event in journal.replay(CRITIC_EVENT):
        if event.payload.get("item_id") == item_id:
            c_actor = event.payload.get("critic_actor")
            if isinstance(c_actor, str) and c_actor.strip():
                actors.append(c_actor.strip())
    return actors


def submit_item(
    journal: Journal,
    *,
    organ: str,
    tuple_: dict,
    summary: str,
    artifact_sha256: str,
    producer_actor: str,
    now,
    item_id: str | None = None,
    dry_run: bool = True,
    held_out: bool = False,
    critic_score: float | None = None,
    critic_verdict: str | None = None,
    critic_actor: str | None = None,
    mission_id: str | None = None,
    action_id: str | None = None,
    target_event_id: str | None = None,
    cognitive_forcing: dict | None = None,
) -> dict:
    """Queue one Dry-Run artifact or decision on the Journal for founder grading.

    The recorded tuple is the engine's, not the submitter's: the class and target come from the capability's manifest,
    and with ``mission_id`` and ``action_id`` the whole tuple comes from that signed strategy. Otherwise a misspelled
    class would send the founder's reject to a tuple nothing runs under. Without an action the budget band is the
    submitter's word; ``check_drift`` allows for that."""
    from greg import autonomy as _mod

    if not isinstance(organ, str) or not organ.strip() or len(organ.strip()) > 100:
        raise ValueError("organ must be a non-empty string (<= 100 chars)")
    organ_clean = organ.strip()
    canon_tuple = _mod.canonical_tuple(tuple_)
    if mission_id and action_id:
        spec = next((e.payload.get("spec") or {} for e in journal.replay("mission.registered")
                     if e.payload.get("mission_id") == mission_id), {})
        if not any(s.get("action_id") == action_id for s in spec.get("strategies", [])):
            raise ValueError(f"no registered mission {mission_id!r} has an action {action_id!r}")
        canon_tuple = _mod.tuple_of(journal, spec, action_id)
    canon_tuple = _mod.engine_tuple(journal, canon_tuple)
    if canon_tuple is None:
        raise ValueError("the item's capability is not known to this body")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > _MAX_SUMMARY:
        raise ValueError(f"summary must be a non-empty string (<= {_MAX_SUMMARY} chars)")
    digest = _validate_digest(artifact_sha256)
    if not isinstance(producer_actor, str) or not producer_actor.strip() or len(producer_actor.strip()) > 200:
        raise ValueError("producer_actor must be a non-empty string (<= 200 chars)")
    producer = producer_actor.strip()
    if not isinstance(dry_run, bool) or not isinstance(held_out, bool):
        raise ValueError("dry_run and held_out must be booleans")

    critic_fields = (critic_score, critic_verdict, critic_actor)
    c_score = c_verdict = c_actor = None
    if any(v is not None for v in critic_fields):
        if any(v is None for v in critic_fields):
            raise ValueError("critic_score, critic_verdict and critic_actor must all be supplied together")
        if critic_verdict not in VERDICTS:
            raise ValueError(f"critic_verdict must be one of {VERDICTS}")
        c_score = _validate_score("critic_score", critic_score)
        c_actor = _validate_actor("critic_actor", critic_actor)
        if _same_actor(c_actor, producer):
            raise ValueError("critic_actor may not grade its own artifact (producer_actor)")
        c_verdict = critic_verdict

    if item_id is None:
        item_id = "grd-" + sha256_json({
            "organ": organ_clean,
            "tuple": canon_tuple,
            "artifact_sha256": digest,
            "producer_actor": producer,
            "summary": summary.strip(),
        })[7:27]
    elif not isinstance(item_id, str) or not item_id.strip() or len(item_id.strip()) > 128:
        raise ValueError("item_id must be a non-empty string (<= 128 chars)")
    else:
        item_id = item_id.strip()

    for opt_name, opt_val in (("mission_id", mission_id), ("action_id", action_id),
                              ("target_event_id", target_event_id)):
        if opt_val is not None and (not isinstance(opt_val, str) or not opt_val.strip() or len(opt_val) > 200):
            raise ValueError(f"{opt_name} must be a non-empty string (<= 200 chars) or None")

    cf_clean = None
    if cognitive_forcing is not None:
        if not isinstance(cognitive_forcing, dict):
            raise ValueError("cognitive_forcing must be a mapping or None")
        cf_clean = {}
        for k in ("counter_hypothesis", "falsification_test", "what_would_change_mind"):
            val = cognitive_forcing.get(k)
            if not isinstance(val, str) or not val.strip() or len(val) > _MAX_SUMMARY:
                raise ValueError(f"cognitive_forcing[{k!r}] must be a non-empty string (<= {_MAX_SUMMARY} chars)")
            cf_clean[k] = val.strip()

    record = {
        "item_id": item_id,
        "organ": organ_clean,
        "tuple": canon_tuple,
        "summary": summary.strip(),
        "artifact_sha256": digest,
        "dry_run": dry_run,
        "held_out": held_out,
        "critic_score": c_score,
        "critic_verdict": c_verdict,
        "critic_actor": c_actor,
        "producer_actor": producer,
        "mission_id": mission_id.strip() if mission_id else None,
        "action_id": action_id.strip() if action_id else None,
        "target_event_id": target_event_id.strip() if target_event_id else None,
        "created_at": iso(now),
    }
    if cf_clean is not None:
        record["cognitive_forcing"] = cf_clean
    held = journal.retained(ITEM_EVENT, item_id)
    if held is not None and {**held.payload, "created_at": None} == {**record, "created_at": None}:
        return held.payload         # the same item submitted again (a retry): only the time differs
    return journal.record(ITEM_EVENT, record, key=item_id).payload


def record_critic_score(
    journal: Journal,
    item_id: str,
    *,
    critic_verdict: str,
    critic_score: float,
    critic_actor: str,
    now,
) -> dict:
    """Append an independent Quality Critic prediction without writing a founder grade."""
    item_event = _find_item_event(journal, item_id)
    if item_event is None:
        raise ValueError(f"unknown grading item {item_id!r}")
    if any(e.payload.get("item_id") == item_id for e in journal.replay(GRADED_EVENT)):
        raise ValueError(f"cannot record critic score after item {item_id!r} is graded (already graded)")
    if critic_verdict not in VERDICTS:
        raise ValueError(f"critic_verdict must be one of {VERDICTS}")
    score = _validate_score("critic_score", critic_score)
    actor = _validate_actor("critic_actor", critic_actor)
    if _same_actor(actor, item_event.payload["producer_actor"]):
        raise ValueError("critic_actor may not grade its own artifact (producer_actor)")
    if any(e.payload.get("item_id") == item_id for e in journal.replay(GRADED_EVENT)):
        raise ValueError("this item is already graded; a critic score after the verdict predicts nothing")

    score_id = "crt-" + sha256_json({
        "item_id": item_id,
        "critic_actor": actor,
        "critic_verdict": critic_verdict,
        "critic_score": score,
        "at": iso(now),
    })[7:27]
    record = {
        "score_id": score_id,
        "item_id": item_id,
        "organ": item_event.payload["organ"],
        "tuple": item_event.payload["tuple"],
        "critic_verdict": critic_verdict,
        "critic_score": score,
        "critic_actor": actor,
        "at": iso(now),
    }
    return journal.record(CRITIC_EVENT, record, key=[item_id, actor, score_id]).payload


def _has_verified_founder_grade(journal: Journal, item_id: str) -> bool:
    """Return True iff ``item_id`` already carries a cryptographically verified founder-signed grade."""
    from greg import autonomy as _mod
    return any(e.payload.get("item_id") == item_id for e in _mod._verified_founder_grades(journal))


def record_grade(
    journal: Journal,
    item_id: str,
    verdict: str,
    *,
    reason: str = "",
    edits=None,
    actor: str,
    now,
    command_digest: str | None = None,
    book=None,
    quality_floor: float = DEFAULT_QUALITY_FLOOR,
    signer_verified: bool = False,
) -> dict:
    """Append a founder verdict for one queued item; immediately checks drift and demotes on reject.

    ``signer_verified``: the body verified the signature of the command that carries this grade, so ``actor`` is
    who signed it and is not compared with the names the submitter wrote on the item."""
    if command_digest is not None and (not isinstance(command_digest, str) or not command_digest.strip()):
        raise ValueError("command_digest must be a non-empty string or None")
    retained_by_cmd = journal.retained(GRADED_EVENT, command_digest) if command_digest is not None else None
    if retained_by_cmd is not None and retained_by_cmd.payload.get("item_id") != item_id:
        raise ValueError(f"command_digest {command_digest!r} already recorded for a different item")

    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    item_event = _find_item_event(journal, item_id)
    if item_event is None:
        raise ValueError(f"unknown grading item {item_id!r}")
    floor = _validate_quality_floor(quality_floor)
    if retained_by_cmd is not None:
        check_drift(
            journal,
            now=now,
            tuple_=item_event.payload["tuple"],
            quality_floor=floor,
            book=book,
        )
        return retained_by_cmd.payload
    is_signed_reject = bool(
        signer_verified
        and isinstance(actor, str)
        and (actor == "founder" or actor.startswith("device:"))
        and verdict == "reject"
    )
    if not is_signed_reject:
        already = (
            _has_verified_founder_grade(journal, item_id)
            if (signer_verified and actor == "founder")
            else any(e.payload.get("item_id") == item_id for e in journal.replay(GRADED_EVENT))
        )
        if already:
            raise ValueError(f"item {item_id!r} has already been graded")
    if not isinstance(reason, str) or len(reason) > _MAX_REASON:
        raise ValueError(f"reason must be a string (<= {_MAX_REASON} chars)")
    reason_clean = reason.strip()
    if verdict == "reject" and not reason_clean:
        if signer_verified:
            reason_clean = "no reason given"
        else:
            raise ValueError("reject verdict requires a non-empty reason")
    _validate_edits(edits)

    if signer_verified:
        grader = actor      # a name match here would let a producer called "founder-outreach" refuse the founder
    else:
        grader = _validate_grader_for_item(journal, item_event.payload, actor)
    floor = _validate_quality_floor(quality_floor)

    quality_score = VERDICT_SCORES[verdict]
    grade_id = "gde-" + sha256_json({
        "item_id": item_id,
        "actor": grader,
        "verdict": verdict,
        "reason": reason_clean,
        "edits": edits,
        "command_digest": command_digest,
        "at": iso(now),
    })[7:27]
    record = {
        "grade_id": grade_id,
        "item_id": item_id,
        "tuple": item_event.payload["tuple"],
        "organ": item_event.payload["organ"],
        "verdict": verdict,
        "reason": reason_clean,
        "edits": edits,
        "actor": grader,
        "held_out": bool(item_event.payload.get("held_out")),
        "quality_score": quality_score,
        "command_digest": command_digest,
        "at": iso(now),
    }
    key = command_digest if command_digest else [item_id, grader, grade_id]
    # A signed command applied again after a crash finds its grade already recorded, at the earlier time. Keep that
    # one and go on: what follows the grade (the demotion) may be exactly what the crash cut off.
    event = (journal.retained(GRADED_EVENT, key) if command_digest else None)         or journal.record(GRADED_EVENT, record, key=key)
    check_drift(
        journal,
        now=now,
        tuple_=item_event.payload["tuple"],
        quality_floor=floor,
        book=book,
    )
    return event.payload


def is_grading_item(journal: Journal, target_event_id: str | None) -> bool:
    """Return True iff ``target_event_id`` names a retained ``greg.grading.item`` event."""
    if not isinstance(target_event_id, str) or not target_event_id:
        return False
    return any(e.event_id == target_event_id for e in journal.replay(ITEM_EVENT))


def validate_signed_critique(
    journal: Journal,
    *,
    target_event_id: str,
    verdict: str,
    evidence_type: str,
    text: str,
    principal: str = "founder",
    command_digest: str | None = None,
) -> dict | None:
    """Pure read-only validator for a CRITIQUE targeting a ``greg.grading.item`` event.

    Returns ``None`` for a plain ``note`` without ``APPROVE_WITH_EDITS_PREFIX``.
    """
    if not isinstance(target_event_id, str) or not target_event_id:
        raise ValueError("target_event_id must be a non-empty string")
    item_event = next((e for e in journal.replay(ITEM_EVENT) if e.event_id == target_event_id), None)
    if item_event is None:
        raise ValueError(f"grading item event {target_event_id!r} not found")
    if evidence_type not in ("founder_judgment", "objective_failure"):
        raise ValueError(f"unknown evidence type {evidence_type!r}")
    if not isinstance(text, str):
        raise ValueError("critique text must be a string")

    edits = None
    if verdict == "accept":
        mapped_verdict = "approve"
        reason = text.strip()[:_MAX_REASON]
    elif verdict == "reject":
        mapped_verdict = "reject"
        is_enrolled = isinstance(principal, str) and (principal == "founder" or principal.startswith("device:"))
        reason = text.strip()[:_MAX_REASON] or ("no reason given" if is_enrolled else "")
        if not reason:
            raise ValueError("reject verdict requires a non-empty reason")
    elif verdict == "note":
        if not text.startswith(APPROVE_WITH_EDITS_PREFIX):
            return None
        suffix = text[len(APPROVE_WITH_EDITS_PREFIX):]
        if len(suffix) > MAX_EDIT_TEXT_LEN:
            raise ValueError("approve_with_edits payload exceeds size limit")
        try:
            parsed = json.loads(suffix, parse_constant=_reject_non_finite_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"malformed approve_with_edits JSON: {exc}") from exc
        if not isinstance(parsed, dict) or set(parsed) - {"reason", "edits"}:
            raise ValueError("approve_with_edits JSON must be a mapping with only 'reason' and/or 'edits'")
        raw_reason = parsed.get("reason", "")
        if not isinstance(raw_reason, str) or len(raw_reason) > _MAX_REASON:
            raise ValueError("approve_with_edits reason must be a string within length limit")
        reason = raw_reason.strip()
        edits = parsed.get("edits")
        _validate_edits(edits)
        mapped_verdict = "approve_with_edits"
    else:
        raise ValueError(f"unsupported critique verdict {verdict!r} for grading item")

    item_id = item_event.payload["item_id"]
    if command_digest is not None:
        retained = journal.retained(GRADED_EVENT, command_digest)
        if retained is not None:
            if retained.payload.get("item_id") != item_id:
                raise ValueError(f"command_digest {command_digest!r} already recorded for a different item")
            return {
                "item_id": item_id,
                "verdict": mapped_verdict,
                "reason": reason,
                "edits": edits,
                "actor": retained.payload.get("actor", principal),
            }

    is_signed_reject = bool(
        isinstance(principal, str)
        and (principal == "founder" or principal.startswith("device:"))
        and mapped_verdict == "reject"
    )
    if not is_signed_reject:
        already = (
            _has_verified_founder_grade(journal, item_id)
            if principal == "founder"
            else any(e.payload.get("item_id") == item_id for e in journal.replay(GRADED_EVENT))
        )
        if already:
            raise ValueError(f"item {item_id!r} has already been graded")
    grader = principal if (principal == "founder" or is_signed_reject) else _validate_grader_for_item(journal, item_event.payload, principal)
    return {
        "item_id": item_id,
        "verdict": mapped_verdict,
        "reason": reason,
        "edits": edits,
        "actor": grader,
    }


def apply_signed_critique(
    journal: Journal,
    critique_record: dict,
    *,
    now,
    principal: str = "founder",
    book=None,
) -> dict | None:
    """Fold a verified CRITIQUE targeting a ``greg.grading.item`` event into ``grading.graded``."""
    graded = _grade_critique(journal, critique_record, now=now, principal=principal, book=book)
    settle(journal, now=now, book=book)
    return graded


def settle(journal: Journal, *, now, book=None) -> None:
    """Finish what signed grades require, from the journal alone; safe to repeat and never bricks ticks.

    Runs after every signed grade and at the start of every tick (paused or not), so signed rejects
    (founder or active enrolled device, including pre-upgrade interrupted ``critique.recorded``
    rejects) and verified interrupted approvals survive crashes even after the signed file expires.
    Any kept record that cannot be folded logs one idempotent ``grading.settle_skipped`` marker and
    is skipped so an append-only ledger entry can never stop Body ticks."""
    from greg import autonomy as _mod

    founder_critiques = _mod._accepted_founder_commands(journal, kinds=("CRITIQUE",), allow_devices=False)
    all_critiques = _mod._accepted_founder_commands(journal, kinds=("CRITIQUE",), allow_devices=True)
    verified_cmds = _mod._accepted_graduation_commands(journal)
    raw_cmd_digests = {
        e.payload.get("digest")
        for kind in ("command.accepted", "command.rejected")
        for e in journal.replay(kind)
        if isinstance(e.payload, dict) and isinstance(e.payload.get("digest"), str)
    }
    graded = {
        e.payload.get("command_digest")
        for e in journal.replay(GRADED_EVENT)
        if isinstance(e.payload, dict) and e.payload.get("command_digest")
    }
    skipped = {
        (e.payload.get("source_event_id"), e.payload.get("command_digest"))
        for e in journal.replay(SETTLE_SKIP_EVENT)
        if isinstance(e.payload, dict)
    }
    skipped_digests = {
        e.payload.get("command_digest")
        for e in journal.replay(SETTLE_SKIP_EVENT)
        if isinstance(e.payload, dict) and e.payload.get("command_digest")
    }
    items_by_eid = {e.event_id: e.payload for e in journal.replay(ITEM_EVENT)}

    def _record_skip(source_event_id: str, source_type: str, cmd_digest: str | None, exc: Exception) -> None:
        mark = (source_event_id, cmd_digest)
        if mark in skipped or (cmd_digest and cmd_digest in skipped_digests):
            return
        journal.record(SETTLE_SKIP_EVENT, {
            "source_event_id": source_event_id,
            "source_type": source_type,
            "command_digest": cmd_digest,
            "reason": f"{type(exc).__name__}: {exc}"[:400],
            "at": iso(now),
        }, key=["settle_skip", source_event_id, cmd_digest or ""])
        skipped.add(mark)
        if cmd_digest:
            skipped_digests.add(cmd_digest)

    def _try_fold(crit_rec: dict, *, source_event_id: str, source_type: str, cmd_digest: str, principal: str) -> None:
        try:
            result = _grade_critique(journal, crit_rec, now=now, principal=principal, book=book)
        except ValueError as exc:
            _record_skip(source_event_id, source_type, cmd_digest, exc)
            return
        if result is not None:
            graded.add(cmd_digest)

    for event in journal.replay("critique.recorded"):
        p = event.payload
        if not isinstance(p, dict) or p.get("target_type") != f"greg.{ITEM_EVENT}":
            continue
        cmd_digest = p.get("command_digest")
        if not isinstance(cmd_digest, str) or not cmd_digest or cmd_digest in graded or cmd_digest in skipped_digests:
            continue
        acc = all_critiques.get(cmd_digest)
        if acc is not None:
            env = acc.get("envelope")
            body = env.get("body") if isinstance(env, dict) else None
            if not isinstance(body, dict) or body.get("verdict") not in ("reject", "accept", "note"):
                continue
            target_eid = body.get("target_event_id")
            if target_eid not in items_by_eid or not isinstance(body.get("text", ""), str):
                continue
            crit_rec = {
                "target_type": f"greg.{ITEM_EVENT}",
                "target_event_id": target_eid,
                "verdict": body["verdict"],
                "evidence_type": body.get("evidence_type"),
                "text": body.get("text", ""),
                "command_digest": cmd_digest,
                "signer": acc.get("signer") or "founder",
            }
            _try_fold(crit_rec, source_event_id=event.event_id, source_type="critique.recorded",
                      cmd_digest=cmd_digest, principal=crit_rec["signer"])
        elif cmd_digest in raw_cmd_digests:
            # A command.accepted/command.rejected record exists and failed verification: never fall back to legacy.
            continue
        elif _mod._is_valid_legacy_critique_event(journal, event, items_by_eid):
            if not isinstance(p.get("text"), str):
                continue
            _try_fold(p, source_event_id=event.event_id, source_type="critique.recorded",
                      cmd_digest=cmd_digest, principal=p.get("signer") or "founder")

    for digest, acc in all_critiques.items():
        if digest in graded or digest in skipped_digests:
            continue
        env = acc.get("envelope")
        body = env.get("body") if isinstance(env, dict) else None
        if not isinstance(body, dict) or body.get("verdict") not in ("reject", "accept", "note"):
            continue
        target_eid = body.get("target_event_id")
        if target_eid not in items_by_eid or not isinstance(body.get("text", ""), str):
            continue
        crit_rec = {
            "target_type": f"greg.{ITEM_EVENT}",
            "target_event_id": target_eid,
            "verdict": body["verdict"],
            "evidence_type": body.get("evidence_type"),
            "text": body.get("text", ""),
            "command_digest": digest,
            "signer": acc.get("signer") or "founder",
        }
        _try_fold(crit_rec, source_event_id=fact_id("command.accepted", digest), source_type="command.accepted",
                  cmd_digest=digest, principal=crit_rec["signer"])

    verified_grades = _mod._verified_founder_grades(journal, accepted_critiques=founder_critiques)
    verified_rejects = _mod._verified_reject_grades(journal, accepted_critiques=all_critiques)
    check_drift(
        journal,
        now=now,
        book=book,
        verified_cmds=verified_cmds,
        verified_grades=verified_grades,
        verified_rejects=verified_rejects,
        accepted_critiques=founder_critiques,
    )
    _mod.lower_unearned(journal, now, book, accepted_cmds=verified_cmds)
    _mod.finish_withdrawals(journal, book)


def _grade_critique(journal: Journal, critique_record: dict, *, now, principal: str, book) -> dict | None:
    if not isinstance(critique_record, dict):
        raise ValueError("critique_record must be a mapping")
    if critique_record.get("target_type") != f"greg.{ITEM_EVENT}":
        raise ValueError("critique_record does not target a grading item")
    cmd_digest = critique_record.get("command_digest")
    if not isinstance(cmd_digest, str) or not cmd_digest.strip():
        raise ValueError("critique_record must include command_digest")

    validated = validate_signed_critique(
        journal,
        target_event_id=critique_record.get("target_event_id"),
        verdict=critique_record.get("verdict"),
        evidence_type=critique_record.get("evidence_type"),
        text=critique_record.get("text", ""),
        principal=principal,
        command_digest=cmd_digest,
    )
    if validated is None:
        return None
    return record_grade(
        journal,
        validated["item_id"],
        validated["verdict"],
        reason=validated["reason"],
        edits=validated["edits"],
        actor=validated["actor"],
        now=now,
        command_digest=cmd_digest,
        book=book,
        signer_verified=True,
    )


def _latest_critic_predictions(
    journal: Journal,
    items: dict[str, dict],
    *,
    before_pos_by_item: dict[str, int] | None = None,
) -> dict[str, dict]:
    """The latest prediction per item made before the founder first graded it: a later one is hindsight."""
    pos = journal.positions("")
    if before_pos_by_item is None:
        before_pos_by_item = {}
        for event in journal.replay(GRADED_EVENT):
            iid0 = event.payload.get("item_id")
            if iid0 is not None:
                before_pos_by_item.setdefault(iid0, pos.get(event.event_id, -1))
    preds: dict[str, dict] = {}
    for item_id, item in items.items():
        if item.get("critic_verdict") in VERDICTS and isinstance(item.get("critic_actor"), str):
            preds[item_id] = {
                "verdict": item["critic_verdict"],
                "score": item.get("critic_score"),
                "actor": item["critic_actor"],
            }
    pos = journal.positions("") if before_pos_by_item is not None else {}
    for event in journal.replay(CRITIC_EVENT):
        p = event.payload
        iid = p.get("item_id")
        if iid not in items or p.get("critic_verdict") not in VERDICTS or not isinstance(p.get("critic_actor"), str):
            continue
        if before_pos_by_item is not None and iid in before_pos_by_item:
            if pos.get(event.event_id, -1) >= before_pos_by_item[iid]:
                continue
        preds[iid] = {
            "verdict": p["critic_verdict"],
            "score": p.get("critic_score"),
            "actor": p["critic_actor"],
        }
    return preds


def critic_agreement(
    journal: Journal,
    *,
    organ: str | None = None,
    tuple_: dict | None = None,
    held_out_only: bool = True,
    after_pos: int | None = None,
    since: int | None = None,
    verified_grades: list | None = None,
) -> dict:
    """Measure agreement between pre-grade independent Quality Critic predictions and founder verdicts.

    ``after_pos`` / ``since``: count only verdicts recorded after this ledger position."""
    if after_pos is None and since is not None:
        after_pos = since
    from greg import autonomy as _mod

    target_tkey = _mod.tuple_key(tuple_) if tuple_ is not None else None
    pos = journal.positions("")
    items = {e.payload["item_id"]: e.payload for e in journal.replay(ITEM_EVENT)}
    v_grades = _mod._verified_founder_grades(journal) if verified_grades is None else verified_grades

    first_grade_pos: dict[str, int] = {}
    first_grades: dict[str, dict] = {}
    for _, event in sorted(
        ((pos.get(e.event_id, -1), e) for e in v_grades),
        key=lambda pair: pair[0],
    ):
        p = event.payload
        iid = p.get("item_id")
        if iid not in items or iid in first_grade_pos:
            continue
        ev_pos = pos.get(event.event_id, -1)
        first_grade_pos[iid] = ev_pos
        if after_pos is not None and ev_pos <= after_pos:
            continue
        if p.get("actor") != "founder":
            continue
        first_grades[iid] = p

    preds = _latest_critic_predictions(journal, items, before_pos_by_item=first_grade_pos)

    paired = agreed = false_approves = false_rejects = 0
    for item_id, grade in first_grades.items():
        item = items[item_id]
        if organ is not None and _item_producer_organ(item) != _mod.organ_name(organ):
            continue
        if target_tkey is not None and _mod.tuple_key(item["tuple"]) != target_tkey:
            continue
        if held_out_only and not item.get("held_out"):
            continue
        pred = preds.get(item_id)
        if pred is None:
            continue
        if _same_actor(pred["actor"], item["producer_actor"]) \
                or (not grade.get("command_digest") and _same_actor(pred["actor"], grade["actor"])):
            continue
        paired += 1
        if pred["verdict"] == grade["verdict"]:
            agreed += 1
        elif pred["verdict"] == "approve" and grade["verdict"] == "reject":
            false_approves += 1
        elif pred["verdict"] == "reject" and grade["verdict"] == "approve":
            false_rejects += 1

    agreement_rate = round(agreed / paired, 4) if paired else None
    ready = bool(
        paired >= DEFAULT_MIN_HELD_OUT
        and agreement_rate is not None
        and agreement_rate >= DEFAULT_CRITIC_AGREEMENT_FLOOR
        and false_approves == 0
    )
    return {
        "paired": paired,
        "agreed": agreed,
        "agreement_rate": agreement_rate,
        "false_approves": false_approves,
        "false_rejects": false_rejects,
        "held_out_only": bool(held_out_only),
        "ready_for_calibration": ready,
    }


def calibrate_floor(
    journal: Journal,
    organ: str,
    *,
    default_floor: float = DEFAULT_QUALITY_FLOOR,
    min_samples: int = DEFAULT_MIN_HELD_OUT,
    verified_grades: list | None = None,
) -> dict:
    """Compute a monotonic per-organ quality floor from verified founder held-out grades (never lowers below default_floor)."""
    from greg import autonomy as _mod

    if not isinstance(organ, str) or not organ.strip():
        raise ValueError("organ must be a non-empty string")
    organ_clean = organ.strip()
    floor = _validate_score("default_floor", default_floor)
    if not isinstance(min_samples, int) or isinstance(min_samples, bool) or min_samples < 1:
        raise ValueError("min_samples must be an integer >= 1")

    pos = journal.positions("")
    v_grades = _mod._verified_founder_grades(journal) if verified_grades is None else verified_grades
    first_held_out: dict[str, float] = {}
    for _, event in sorted(
        ((pos.get(e.event_id, -1), e) for e in v_grades),
        key=lambda pair: pair[0],
    ):
        p = event.payload
        iid = p.get("item_id")
        if (_mod.organ_name(p.get("organ")) == _mod.organ_name(organ_clean) and p.get("held_out")
                and p.get("actor") == "founder" and isinstance(iid, str) and iid not in first_held_out):
            first_held_out[iid] = VERDICT_SCORES.get(p.get("verdict"), 0.0)
    scores = list(first_held_out.values())
    agreement = critic_agreement(journal, organ=organ_clean, held_out_only=True, verified_grades=v_grades)

    if len(scores) < min_samples:
        return {
            "organ": organ_clean,
            "default_floor": floor,
            "calibrated_floor": floor,
            "held_out_samples": len(scores),
            "agreement": agreement,
            "calibrated": False,
            "reason": f"insufficient held-out samples ({len(scores)} < {min_samples})",
        }

    mean_score = sum(scores) / len(scores)
    if agreement["false_approves"] > 0 or (
        agreement["agreement_rate"] is not None and agreement["agreement_rate"] < DEFAULT_CRITIC_AGREEMENT_FLOOR
    ):
        calibrated = max(floor, 0.95)
    else:
        calibrated = round(max(floor, min(1.0, mean_score)), 4)
    return {
        "organ": organ_clean,
        "default_floor": floor,
        "calibrated_floor": calibrated,
        "held_out_samples": len(scores),
        "agreement": agreement,
        "calibrated": True,
        "reason": "held-out calibration applied (monotonic floor)",
    }


def check_drift(
    journal: Journal,
    *,
    now,
    organ: str | None = None,
    tuple_: dict | None = None,
    quality_floor: float = DEFAULT_QUALITY_FLOOR,
    agreement_floor: float = DEFAULT_CRITIC_AGREEMENT_FLOOR,
    min_held_out: int = DEFAULT_MIN_HELD_OUT,
    window: int = DEFAULT_WINDOW,
    book=None,
    verified_cmds: dict | None = None,
    verified_grades: list | None = None,
    verified_rejects: list | None = None,
    accepted_critiques: dict | None = None,
) -> list[dict]:
    """Detect quality/agreement drift per organ and tuple; demote the tuple to SHADOW (A0) at once.

    Each organ's grades are judged alone, so one organ's good work never hides another's drift. The demotion covers
    every organ on the tuple (autonomy.organ_stages says why)."""
    from greg import autonomy as _mod

    q_floor = _validate_quality_floor(quality_floor)
    a_floor = _validate_score("agreement_floor", agreement_floor)
    if not isinstance(min_held_out, int) or isinstance(min_held_out, bool) or min_held_out < 1:
        raise ValueError("min_held_out must be an integer >= 1")
    if not isinstance(window, int) or isinstance(window, bool) or window < 1:
        raise ValueError("window must be an integer >= 1")

    filter_tkey = _mod.tuple_key(tuple_) if tuple_ is not None else None
    pos = journal.positions("")
    items_by_id: dict[str, dict] = {}
    tuples_seen: dict[tuple, tuple[dict, str]] = {}
    explicit_by_pair: dict[tuple, bool] = {}
    for event in journal.replay(ITEM_EVENT):
        p = event.payload
        iid = p.get("item_id")
        if isinstance(iid, str) and iid:
            items_by_id[iid] = p
        own = _item_producer_organ(p)
        if organ is not None and own != _mod.organ_name(organ):
            continue
        tk = _mod._event_tuple_key(p)
        if tk is None:          # not a tuple: this runs every tick, so a bad record must not stop the body
            continue
        t = dict(zip(_mod.TUPLE, tk))
        if filter_tkey is not None and tk != filter_tkey:
            continue
        tuples_seen.setdefault((tk, own), (t, p.get("organ", "")))
        if _has_explicit_organ_producer(p):
            explicit_by_pair[(tk, own)] = True

    def _grade_effective_organ(ev) -> str:
        iid = ev.payload.get("item_id")
        if isinstance(iid, str) and iid in items_by_id:
            return _item_producer_organ(items_by_id[iid])
        return _mod.organ_name(ev.payload.get("organ"))

    v_cmds = _mod._accepted_graduation_commands(journal) if verified_cmds is None else verified_cmds
    held_stage_keys = set(_mod.organ_stages(journal, accepted_cmds=v_cmds))
    v_grades = (
        _mod._verified_founder_grades(journal, accepted_critiques=accepted_critiques)
        if verified_grades is None
        else verified_grades
    )
    v_rejects = _mod._verified_reject_grades(journal) if verified_rejects is None else verified_rejects
    alerts = []
    for tk, own in sorted(tuples_seen):
        t, organ_name = tuples_seen[tk, own]
        is_explicit_prod = explicit_by_pair.get((tk, own), False)
        reset_candidates = [
            pos.get(e.event_id, -1)
            for e in journal.replay("autonomy.regressed")
            if _mod._event_tuple_key(e.payload) == tk
            and (not e.payload.get("subject") or _mod.organ_name(e.payload["subject"]) == own)
        ]
        # Only count a DRIFT_EVENT as a reset once its matching autonomy.regressed exists (crash safety!).
        reg_positions = list(reset_candidates)
        for e in journal.replay(DRIFT_EVENT):
            dp = pos.get(e.event_id, -1)
            drift_org = e.payload.get("subject") if "subject" in e.payload else e.payload.get("organ")
            if (_mod._event_tuple_key(e.payload) == tk
                    and (not drift_org or _mod.organ_name(drift_org) == own)
                    and any(rp > dp for rp in reg_positions)):
                reset_candidates.append(dp)
        for e in journal.replay("autonomy.graduated"):
            cmd_digest = e.payload.get("command_digest")
            if (_mod._event_tuple_key(e.payload) == tk
                    and _mod.organ_name(e.payload.get("subject")) == own
                    and isinstance(cmd_digest, str)
                    and cmd_digest in v_cmds
                    and e.event_id == fact_id("autonomy.graduated", cmd_digest)):
                reset_candidates.append(pos.get(e.event_id, -1))
        reset_pos = max(reset_candidates, default=-1)
        post_reset_raw = [
            e for _, e in sorted(
                ((pos.get(e.event_id, -1), e) for e in v_grades
                 if _mod._event_tuple_key(e.payload) == tk
                 and _grade_effective_organ(e) == own
                 and pos.get(e.event_id, -1) > reset_pos),
                key=lambda pair: pair[0],
            )
        ]
        post_reset_rejects = [
            e for _, e in sorted(
                ((pos.get(e.event_id, -1), e) for e in v_rejects
                 if _mod._event_tuple_key(e.payload) == tk
                 and _grade_effective_organ(e) == own
                 and pos.get(e.event_id, -1) > reset_pos),
                key=lambda pair: pair[0],
            )
        ]
        if not post_reset_raw and not post_reset_rejects:
            continue
        unique_grades = _mod.distinct_item_grades(journal, post_reset_raw)
        founder_grades = list(unique_grades)
        recent = founder_grades[-window:]
        rolling_quality = (
            sum(VERDICT_SCORES.get(e.payload.get("verdict"), float(e.payload.get("quality_score", 0.0))) for e in recent) / len(recent)
            if recent else None
        )
        agree = critic_agreement(
            journal, organ=own if is_explicit_prod else organ_name, tuple_=t, held_out_only=True, after_pos=reset_pos, verified_grades=v_grades
        )
        has_post_reset_held_out = any(e.payload.get("held_out") for e in founder_grades)

        reasons = []
        if post_reset_rejects or any(e.payload.get("verdict") == "reject" for e in post_reset_raw):
            if any(e.payload.get("actor") == "founder" for e in post_reset_rejects) or any(
                e.payload.get("verdict") == "reject" for e in post_reset_raw
            ):
                reasons.append("founder reject verdict recorded")
            else:
                reasons.append("signed device reject verdict recorded")
        if rolling_quality is not None and rolling_quality < q_floor:
            reasons.append(f"rolling quality {rolling_quality:.4f} below floor {q_floor:.4f}")
        if has_post_reset_held_out and agree["paired"] >= min_held_out:
            if agree["false_approves"] > 0:
                reasons.append(f"critic false approvals detected ({agree['false_approves']})")
            if agree["agreement_rate"] is not None and agree["agreement_rate"] < a_floor:
                reasons.append(f"critic agreement {agree['agreement_rate']:.4f} below floor {a_floor:.4f}")

        if not reasons:
            continue

        all_post = [*post_reset_raw, *post_reset_rejects]
        trigger_eid = max(all_post, key=lambda ev: pos.get(ev.event_id, -1)).event_id
        reason_str = "; ".join(reasons)
        evidence = {
            "reasons": reasons,
            "trigger_event_id": trigger_eid,
            "recent_count": len(recent),
            "rolling_quality": round(rolling_quality, 4) if rolling_quality is not None else None,
            "quality_floor": q_floor,
            "agreement": agree,
            "agreement_floor": a_floor,
        }
        held_on_tk = {org for org, k in held_stage_keys if k == tk}
        # Scope demotion to the real producer when explicitly identified (organ:*) or matching a graduated holder;
        # otherwise demote every organ on the tuple so a wrong/typoed organ label cannot dodge demotion.
        tk_subject = f"organ:{own}" if (own and (is_explicit_prod or own in held_on_tk)) else None
        drift_organ_label = own if tk_subject else None
        drift_key = [list(tk), trigger_eid, sha256_json(reason_str)]
        drift_event = journal.retained(DRIFT_EVENT, drift_key) or journal.record(DRIFT_EVENT, {
            "tuple": t,
            "organ": drift_organ_label,
            "subject": tk_subject,
            **({"reported_organ": organ_name} if _mod.organ_name(organ_name) != own else {}),
            "reasons": reasons,
            "reason": reason_str,
            "trigger_event_id": trigger_eid,
            "evidence": evidence,
            "demoted_to": "SHADOW",
            "at": iso(now),
        }, key=drift_key)
        # Unless an item names both its mission and its action, its budget band is the submitter's word (submit_item),
        # so rejecting it demotes the same capability, class and target in every band that holds a stage or a standing
        # approval. This tuple comes last: its demotion is what marks the drift handled.
        unverified = {i.payload["item_id"] for i in journal.replay(ITEM_EVENT)
                      if not (i.payload.get("mission_id") and i.payload.get("action_id"))}
        bands = set()
        if any(e.payload.get("verdict") == "reject" and e.payload.get("item_id") in unverified for e in all_post):
            held = {k for _, k in held_stage_keys}
            held |= {k for _, k, _, _ in _mod.standing_approvals(journal, book)}
            bands = {k for k in held if k[:3] == tk[:3] and k != tk}
        for each in [*sorted(bands), tk]:
            held_on_each = {org for org, k in held_stage_keys if k == each}
            each_subject = f"organ:{own}" if (own and (is_explicit_prod or own in held_on_each)) else None
            _mod.demote_tuple(
                journal,
                dict(zip(_mod.TUPLE, each)),
                reason=reason_str,
                evidence=evidence,
                now=now,
                book=book,
                target_stage="SHADOW",
                key=["demote", list(each), trigger_eid, sha256_json(reason_str)],
                subject=each_subject,
                demotion_kind="drift",
            )
        alerts.append(drift_event.payload)
    return alerts


def draft_check(journal: Journal, mission_id: str, check_id: str, artifacts) -> tuple[dict | None, dict]:
    """The latest observation of one mission check, and the whole receipted output behind it (``{}`` without one)."""
    from greg.missions import artifact_output
    seen = next((e.payload for e in reversed(journal.replay("mission.observed"))
                 if e.payload.get("mission_id") == mission_id and e.payload.get("check_id") == check_id
                 and e.payload.get("receipt")), None)
    record = journal.ledger.find(seen["receipt"]) if seen else None
    result = record.payload.get("result", {}) if record is not None else {}
    output = result.get("output") or {}
    if output and (whole := artifact_output(result, artifacts, source=check_id)) is not None:
        output = whole
    return seen, output


def style_findings(journal: Journal, item: dict, artifacts) -> list[str] | None:
    """What DALEOBANKS's word rules said about exactly the text of this item: ``[]`` when they found nothing, None
    when no DALEOBANKS check of this text can be read. None is never the same answer as ``[]``."""
    from greg.missions import Unbound
    spec = next((e.payload.get("spec") or {} for e in journal.replay("mission.registered")
                 if item.get("mission_id") and e.payload.get("mission_id") == item["mission_id"]), {})
    draft = next((s.get("params", {}).get("relative_path") for s in spec.get("strategies", [])
                  if s.get("action_id") == item.get("action_id")), None)
    for check in spec.get("success_checks", []):
        sensor = check.get("sensor") or {}
        if draft and sensor.get("capability") == "daleobanks.verify" and sensor.get("params", {}).get("draft") == draft:
            try:
                _, output = draft_check(journal, item["mission_id"], check["check_id"], artifacts)
            except Unbound:                 # the kept output is gone or altered
                return None
            found = output.get("style_findings")
            if output.get("draft_sha256") == item["artifact_sha256"] and isinstance(found, list):
                return [str(f) for f in found]
    return None


def desk_snapshot(journal: Journal, *, organ: str | None = None) -> dict:
    """Pure read-only snapshot for the Founder Grading Desk (never mutates the ledger)."""
    from greg import autonomy as _mod

    item_events = journal.replay(ITEM_EVENT)
    all_items = []
    for e in item_events:
        p = e.payload
        if organ is not None and p.get("organ") != organ:
            continue
        all_items.append({**p, "event_id": e.event_id})

    v_grades = _mod._verified_founder_grades(journal)
    verified_eids = {e.event_id for e in v_grades}
    graded_events = [
        {**e.payload, "verified": e.event_id in verified_eids}
        for e in journal.replay(GRADED_EVENT)
        if organ is None or e.payload.get("organ") == organ
    ]
    graded_ids = {g["item_id"] for g in graded_events}
    verified_graded_ids = {g["item_id"] for g in graded_events if g["verified"]}
    pending = [i for i in all_items if i["item_id"] not in verified_graded_ids]
    drift_alerts = [
        e.payload for e in journal.replay(DRIFT_EVENT)
        if organ is None or e.payload.get("organ") == organ
    ]
    stages = _mod.organ_stages(journal)
    if organ is not None:
        organ_tkeys = {_mod.tuple_key(i["tuple"]) for i in all_items}
        graduations = [stages[k] for k in sorted(stages) if k[0] == _mod.organ_name(organ) or k[1] in organ_tkeys]
    else:
        graduations = [stages[k] for k in sorted(stages)]
    agreement = critic_agreement(journal, organ=organ, held_out_only=True, verified_grades=v_grades)

    if organ is not None:
        calibration = {organ: calibrate_floor(journal, organ, verified_grades=v_grades)}
    else:
        organs = sorted({i["organ"] for i in all_items if i.get("organ")})
        calibration = {org: calibrate_floor(journal, org, verified_grades=v_grades) for org in organs}

    return {
        "pending": pending,
        "graded": graded_events,
        "drift_alerts": drift_alerts,
        "critic_agreement": agreement,
        "graduations": graduations,
        "quality_floor": DEFAULT_QUALITY_FLOOR,
        "calibration": calibration,
        "summary": {
            "pending": len(pending),
            "graded": len(graded_ids),
            "drift_alerts": len(drift_alerts),
            "effective_graduations": len(graduations),
        },
    }
