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
* Drift triggers immediate demotion: a founder reject, rolling quality below
  the floor, held-out critic false approvals, or held-out disagreement emits
  ``grading.drift_detected`` and demotes the tuple back to ``SHADOW`` (``A0``),
  withdrawing matching standing unpaid approvals when ``book`` is provided.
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


def _validate_score(name: str, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    fval = float(value)
    if not math.isfinite(fval) or not 0.0 <= fval <= 1.0:
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    return fval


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
) -> dict:
    """Queue one Dry-Run artifact or decision on the Journal for founder grading."""
    from greg import autonomy as _mod

    if not isinstance(organ, str) or not organ.strip() or len(organ.strip()) > 100:
        raise ValueError("organ must be a non-empty string (<= 100 chars)")
    organ_clean = organ.strip()
    canon_tuple = _mod.canonical_tuple(tuple_)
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
        raise ValueError(f"cannot record critic score after item {item_id!r} is graded")
    if critic_verdict not in VERDICTS:
        raise ValueError(f"critic_verdict must be one of {VERDICTS}")
    score = _validate_score("critic_score", critic_score)
    actor = _validate_actor("critic_actor", critic_actor)
    if _same_actor(actor, item_event.payload["producer_actor"]):
        raise ValueError("critic_actor may not grade its own artifact (producer_actor)")
    for graded_ev in journal.replay(GRADED_EVENT):
        if graded_ev.payload.get("item_id") == item_id and _same_actor(actor, str(graded_ev.payload.get("actor", ""))):
            raise ValueError("critic_actor may not match the founder grader for the same item")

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
) -> dict:
    """Append an immutable founder verdict for one queued item and immediately run drift detection."""
    if command_digest is not None and (not isinstance(command_digest, str) or not command_digest.strip()):
        raise ValueError("command_digest must be a non-empty string or None")
    if command_digest is not None:
        retained = journal.retained(GRADED_EVENT, command_digest)
        if retained is not None:
            if retained.payload.get("item_id") != item_id:
                raise ValueError(f"command_digest {command_digest!r} already recorded for a different item")
            return retained.payload

    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    item_event = _find_item_event(journal, item_id)
    if item_event is None:
        raise ValueError(f"unknown grading item {item_id!r}")
    if any(e.payload.get("item_id") == item_id for e in journal.replay(GRADED_EVENT)):
        raise ValueError(f"item {item_id!r} has already been graded")
    if not isinstance(reason, str) or len(reason) > _MAX_REASON:
        raise ValueError(f"reason must be a string (<= {_MAX_REASON} chars)")
    reason_clean = reason.strip()
    if verdict == "reject" and not reason_clean:
        raise ValueError("reject verdict requires a non-empty reason")
    _validate_edits(edits)

    grader = _validate_grader_for_item(journal, item_event.payload, actor)
    floor = _validate_score("quality_floor", quality_floor)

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
    event = journal.record(GRADED_EVENT, record, key=key)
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
        reason = text.strip()[:_MAX_REASON]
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

    if any(e.payload.get("item_id") == item_id for e in journal.replay(GRADED_EVENT)):
        raise ValueError(f"item {item_id!r} has already been graded")
    grader = _validate_grader_for_item(journal, item_event.payload, principal)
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
    )


def _latest_critic_predictions(
    journal: Journal,
    items: dict[str, dict],
    *,
    before_pos_by_item: dict[str, int] | None = None,
) -> dict[str, dict]:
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
) -> dict:
    """Measure agreement between pre-grade independent Quality Critic predictions and founder verdicts."""
    from greg import autonomy as _mod

    target_tkey = _mod.tuple_key(tuple_) if tuple_ is not None else None
    pos = journal.positions("")
    items = {e.payload["item_id"]: e.payload for e in journal.replay(ITEM_EVENT)}

    first_grade_pos: dict[str, int] = {}
    first_grades: dict[str, dict] = {}
    for _, event in sorted(
        ((pos.get(e.event_id, -1), e) for e in journal.replay(GRADED_EVENT)),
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
        if organ is not None and item.get("organ") != organ:
            continue
        if target_tkey is not None and _mod.tuple_key(item["tuple"]) != target_tkey:
            continue
        if held_out_only and not item.get("held_out"):
            continue
        pred = preds.get(item_id)
        if pred is None:
            continue
        if _same_actor(pred["actor"], item["producer_actor"]) or _same_actor(pred["actor"], grade["actor"]):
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
) -> dict:
    """Compute a monotonic per-organ quality floor from founder held-out grades (never lowers below default_floor)."""
    if not isinstance(organ, str) or not organ.strip():
        raise ValueError("organ must be a non-empty string")
    organ_clean = organ.strip()
    floor = _validate_score("default_floor", default_floor)
    if not isinstance(min_samples, int) or isinstance(min_samples, bool) or min_samples < 1:
        raise ValueError("min_samples must be an integer >= 1")

    pos = journal.positions("")
    first_held_out: dict[str, float] = {}
    for _, event in sorted(
        ((pos.get(e.event_id, -1), e) for e in journal.replay(GRADED_EVENT)),
        key=lambda pair: pair[0],
    ):
        p = event.payload
        iid = p.get("item_id")
        if (p.get("organ") == organ_clean and p.get("held_out")
                and p.get("actor") == "founder" and isinstance(iid, str) and iid not in first_held_out):
            first_held_out[iid] = VERDICT_SCORES.get(p.get("verdict"), 0.0)
    scores = list(first_held_out.values())
    agreement = critic_agreement(journal, organ=organ_clean, held_out_only=True)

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
) -> list[dict]:
    """Detect quality/agreement drift per tuple and immediately demote to SHADOW (A0)."""
    from greg import autonomy as _mod

    q_floor = _validate_score("quality_floor", quality_floor)
    a_floor = _validate_score("agreement_floor", agreement_floor)
    if not isinstance(min_held_out, int) or isinstance(min_held_out, bool) or min_held_out < 1:
        raise ValueError("min_held_out must be an integer >= 1")
    if not isinstance(window, int) or isinstance(window, bool) or window < 1:
        raise ValueError("window must be an integer >= 1")

    filter_tkey = _mod.tuple_key(tuple_) if tuple_ is not None else None
    pos = journal.positions("")
    tuples_seen: dict[tuple[str, ...], tuple[dict, str]] = {}
    for event in journal.replay(ITEM_EVENT):
        p = event.payload
        if organ is not None and p.get("organ") != organ:
            continue
        t = _mod.canonical_tuple(p["tuple"])
        tk = _mod.tuple_key(t)
        if filter_tkey is not None and tk != filter_tkey:
            continue
        tuples_seen.setdefault(tk, (t, p.get("organ", "")))

    verified_cmds = _mod._accepted_graduation_commands(journal)
    alerts = []
    for tk in sorted(tuples_seen):
        t, organ_name = tuples_seen[tk]
        reset_candidates = [
            pos.get(e.event_id, -1)
            for kind_name in ("autonomy.regressed", DRIFT_EVENT)
            for e in journal.replay(kind_name)
            if isinstance(e.payload.get("tuple"), dict) and _mod.tuple_key(e.payload["tuple"]) == tk
        ]
        for e in journal.replay("autonomy.graduated"):
            cmd_digest = e.payload.get("command_digest")
            if (isinstance(e.payload.get("tuple"), dict)
                    and _mod.tuple_key(e.payload["tuple"]) == tk
                    and isinstance(cmd_digest, str)
                    and cmd_digest in verified_cmds
                    and e.event_id == fact_id("autonomy.graduated", cmd_digest)):
                reset_candidates.append(pos.get(e.event_id, -1))
        reset_pos = max(reset_candidates, default=-1)
        post_reset_raw = [
            e for _, e in sorted(
                ((pos.get(e.event_id, -1), e) for e in journal.replay(GRADED_EVENT)
                 if isinstance(e.payload.get("tuple"), dict)
                 and _mod.tuple_key(e.payload["tuple"]) == tk
                 and pos.get(e.event_id, -1) > reset_pos),
                key=lambda pair: pair[0],
            )
        ]
        if not post_reset_raw:
            continue
        unique_grades = _mod._first_by_item(post_reset_raw)
        founder_grades = [e for e in unique_grades if e.payload.get("actor") == "founder"]
        recent = founder_grades[-window:]
        rolling_quality = (
            sum(VERDICT_SCORES.get(e.payload.get("verdict"), 0.0) for e in recent) / len(recent)
            if recent else None
        )
        agree = critic_agreement(journal, tuple_=t, held_out_only=True, after_pos=reset_pos)
        has_post_reset_held_out = any(e.payload.get("held_out") for e in founder_grades)

        reasons = []
        if any(e.payload.get("verdict") == "reject" for e in post_reset_raw):
            reasons.append("founder reject verdict recorded")
        if rolling_quality is not None and rolling_quality < q_floor:
            reasons.append(f"rolling quality {rolling_quality:.4f} below floor {q_floor:.4f}")
        if has_post_reset_held_out and agree["paired"] >= min_held_out:
            if agree["false_approves"] > 0:
                reasons.append(f"critic false approvals detected ({agree['false_approves']})")
            if agree["agreement_rate"] is not None and agree["agreement_rate"] < a_floor:
                reasons.append(f"critic agreement {agree['agreement_rate']:.4f} below floor {a_floor:.4f}")

        if not reasons:
            continue

        trigger_eid = post_reset_raw[-1].event_id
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
        drift_key = [list(tk), trigger_eid, sha256_json(reason_str)]
        drift_event = journal.retained(DRIFT_EVENT, drift_key) or journal.record(DRIFT_EVENT, {
            "tuple": t,
            "organ": organ_name,
            "reasons": reasons,
            "reason": reason_str,
            "trigger_event_id": trigger_eid,
            "evidence": evidence,
            "demoted_to": "SHADOW",
            "at": iso(now),
        }, key=drift_key)
        _mod.demote_tuple(
            journal,
            t,
            reason=reason_str,
            evidence=evidence,
            now=now,
            book=book,
            target_stage="SHADOW",
            key=["demote", list(tk), trigger_eid, sha256_json(reason_str)],
        )
        alerts.append(drift_event.payload)
    return alerts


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

    graded_events = [
        e.payload for e in journal.replay(GRADED_EVENT)
        if organ is None or e.payload.get("organ") == organ
    ]
    graded_ids = {g["item_id"] for g in graded_events}
    pending = [i for i in all_items if i["item_id"] not in graded_ids]
    drift_alerts = [
        e.payload for e in journal.replay(DRIFT_EVENT)
        if organ is None or e.payload.get("organ") == organ
    ]
    eff = _mod.effective_graduations(journal)
    if organ is not None:
        organ_tkeys = {_mod.tuple_key(i["tuple"]) for i in all_items}
        graduations = [eff[k] for k in sorted(eff) if k in organ_tkeys]
    else:
        graduations = [eff[k] for k in sorted(eff)]
    agreement = critic_agreement(journal, organ=organ, held_out_only=True)

    if organ is not None:
        calibration = {organ: calibrate_floor(journal, organ)}
    else:
        organs = sorted({i["organ"] for i in all_items if i.get("organ")})
        calibration = {org: calibrate_floor(journal, org) for org in organs}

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
