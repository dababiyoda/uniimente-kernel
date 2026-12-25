"""Layer 1 Helmholtz bidirectional efference copies and deterministic homeostatic hooks.

Implements ``3A-Journal-Safe`` pre-action prediction ``o_hat(s_t, a_t)`` and post-action
sensory residual verification ``epsilon_{t+1} = o_{t+1} - o_hat`` with a mechanical
non-retry latch (``EFFERENCE_UNREADABLE_LATCH -> WAIT / ASK``) whenever an external,
write, or efference-guarded call returns an unreadable, missing, or contradictory
post-observation.

Deterministic Layer 1 hooks (zero daemon, zero network, zero authority created):
* Iglewicz-Hoaglin robust anomaly gate (modified Z-score ``0.6745 * (x - med) / MAD``).
* Memetic-Entropy cosine-drift guard (DALEOBANKS voice stability check).
* VSM System 5 Algedonic survival bypass (immediate escalation on critical severity or STOP).
* Thin wrappers delegating directly to existing L1 genome primitives in
  ``greg.cognition.genomes.basal_b`` and ``greg.cognition.genomes.control_b``
  (CUSUM, NLMS, value-tiered token bucket, Hamming SECDED).

Invariant: ``authority_created`` is always ``False`` and ``VEPMC`` is never modified.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
import re
import statistics
from typing import Any

EFFERENCE_SCHEMA_VERSION = "efference/0.1"
EFFERENCE_UNREADABLE_LATCH = "EFFERENCE_UNREADABLE_LATCH"
EFFERENCE_PREDICTED_EVENT = "efference.predicted"
EFFERENCE_RESIDUAL_EVENT = "efference.residual"
EFFERENCE_LATCHED_EVENT = "efference.latched"
EFFERENCE_ALGEDONIC_EVENT = "efference.algedonic"

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CONTRADICTION_STATUSES = frozenset({"ORGAN_CONTRADICTION", "CONTRADICTED", "UNREADABLE", "CORRUPTED"})
_UNREADABLE_ERROR_CODES = frozenset({"UNREADABLE_OUTPUT", EFFERENCE_UNREADABLE_LATCH})
_GUARDED_CONSEQUENCE_CLASSES = frozenset({"external_contact", "financial", "irreversible"})


def _canonical_digest(value: Any) -> str:
    try:
        blob = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str)
    except (TypeError, ValueError):
        blob = repr(value)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8", errors="replace")).hexdigest()


def _is_finite_real(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(float(value))


def predict_post_state(
    target: str,
    action: str,
    params: dict[str, Any] | None = None,
    *,
    consequence_class: str = "read_only",
    dry_run: bool = False,
    expected_keys: tuple[str, ...] | list[str] | None = None,
    expected_status: int | str | bool | None = None,
    expected_numeric: dict[str, float] | None = None,
    expected_sha256: str | None = None,
    schema_version: str = EFFERENCE_SCHEMA_VERSION,
) -> dict[str, Any]:
    """Build the deterministic pre-action efference prediction ``o_hat(s_t, a_t)``.

    Legacy ``read_only`` callers without explicit expectations receive a non-breaking
    structural default (``structural_default=True``) so existing read-only fixtures
    remain compatible while unreadable or contradictory markers still latch.
    """
    norm_target = str(target)
    norm_action = str(action)
    norm_consequence = str(consequence_class or "read_only")
    norm_params = params if isinstance(params, dict) else {}
    params_digest = _canonical_digest(norm_params)

    has_explicit_expectation = any(
        x is not None for x in (expected_keys, expected_status, expected_numeric, expected_sha256)
    )
    guarded = (norm_consequence != "read_only") or has_explicit_expectation
    structural_default = (norm_consequence == "read_only") and not has_explicit_expectation

    keys_list = sorted({str(k) for k in expected_keys}) if expected_keys is not None else None
    numeric_map: dict[str, float] | None = None
    if expected_numeric is not None:
        numeric_map = {}
        for k, v in sorted(expected_numeric.items()):
            if not _is_finite_real(v):
                raise ValueError(f"expected_numeric[{k!r}] must be a finite number")
            numeric_map[str(k)] = float(v)

    prediction_core = {
        "schema_version": schema_version,
        "target": norm_target,
        "action": norm_action,
        "consequence_class": norm_consequence,
        "dry_run": bool(dry_run),
        "params_digest": params_digest,
        "expected_keys": keys_list,
        "expected_status": expected_status,
        "expected_numeric": numeric_map,
        "expected_sha256": expected_sha256,
    }
    return {
        **prediction_core,
        "prediction_id": _canonical_digest(prediction_core),
        "expected_type": "mapping",
        "guarded": guarded,
        "structural_default": structural_default,
        "authority_created": False,
    }


def _latch_result(
    o_hat: dict[str, Any],
    reason: str,
    *,
    observed_type: str,
    contradictions: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": str(o_hat.get("schema_version") or EFFERENCE_SCHEMA_VERSION),
        "prediction_id": str(o_hat.get("prediction_id") or ""),
        "target": str(o_hat.get("target") or ""),
        "action": str(o_hat.get("action") or ""),
        "ok": False,
        "latched": True,
        "latch_code": EFFERENCE_UNREADABLE_LATCH,
        "state": "WAIT_ASK",
        "disposition": "handoff",
        "retry_allowed": False,
        "observed_type": observed_type,
        "residual": None,
        "residual_norm": None,
        "contradictions": list(contradictions or [reason]),
        "reason": reason,
        "authority_created": False,
    }


def _parse_json_candidate(value: str) -> tuple[bool, Any]:
    stripped = value.strip()
    if not stripped:
        return False, None
    try:
        return True, json.loads(stripped)
    except (json.JSONDecodeError, ValueError):
        return False, None


def verify_post_state(
    o_hat: dict[str, Any],
    o_next: Any,
    *,
    force_guard: bool = False,
    numeric_tolerance: float = 1e-6,
) -> dict[str, Any]:
    """Compare observed post-state ``o_{t+1}`` against pre-action prediction ``o_hat``.

    Returns a JSON-safe residual record. When ``o_next`` is unreadable, missing on a
    guarded/write/external call, or contradictory to ``o_hat``, mechanically latches
    ``EFFERENCE_UNREADABLE_LATCH`` with ``retry_allowed=False`` and ``state="WAIT_ASK"``.
    """
    if not isinstance(o_hat, dict):
        return _latch_result({}, "missing or malformed efference prediction o_hat", observed_type=type(o_next).__name__)

    consequence = str(o_hat.get("consequence_class") or "read_only")
    structural_default = bool(o_hat.get("structural_default", consequence == "read_only"))
    strict_guard = bool(force_guard) or (not structural_default) or (consequence in _GUARDED_CONSEQUENCE_CLASSES)
    obs_type = type(o_next).__name__

    if isinstance(o_next, BaseException):
        return _latch_result(
            o_hat,
            f"post-action observation raised {type(o_next).__name__}: {str(o_next)[:200]}",
            observed_type=obs_type,
        )

    if o_next is None:
        if strict_guard:
            return _latch_result(o_hat, "post-action observation is missing (None)", observed_type=obs_type)
        # Non-breaking structural default for legacy read-only fixtures returning None without explicit contract.
        return {
            "schema_version": str(o_hat.get("schema_version") or EFFERENCE_SCHEMA_VERSION),
            "prediction_id": str(o_hat.get("prediction_id") or ""),
            "target": str(o_hat.get("target") or ""),
            "action": str(o_hat.get("action") or ""),
            "ok": True,
            "latched": False,
            "latch_code": None,
            "state": "OBSERVED_STRUCTURAL_DEFAULT",
            "disposition": "continue",
            "retry_allowed": True,
            "observed_type": obs_type,
            "residual": {},
            "residual_norm": 0.0,
            "contradictions": [],
            "reason": "legacy read_only structural default accepted empty observation",
            "authority_created": False,
        }

    parsed = o_next
    if isinstance(o_next, (bytes, bytearray)):
        if len(o_next) == 0:
            return _latch_result(o_hat, "post-action byte observation is empty", observed_type=obs_type)
        try:
            decoded = o_next.decode("utf-8")
        except UnicodeDecodeError:
            return _latch_result(o_hat, "post-action byte observation is invalid UTF-8", observed_type=obs_type)
        ok_json, maybe_obj = _parse_json_candidate(decoded)
        if not ok_json:
            return _latch_result(o_hat, "post-action byte observation is unreadable JSON", observed_type=obs_type)
        parsed = maybe_obj
    elif isinstance(o_next, str):
        if not o_next.strip():
            return _latch_result(o_hat, "post-action text observation is empty", observed_type=obs_type)
        ok_json, maybe_obj = _parse_json_candidate(o_next)
        if ok_json:
            parsed = maybe_obj
        elif strict_guard:
            return _latch_result(o_hat, "post-action text observation is not readable JSON", observed_type=obs_type)

    contradictions: list[str] = []
    residual: dict[str, float] = {}

    if isinstance(parsed, dict):
        if parsed.get("efference_unreadable") is True or parsed.get("unreadable") is True:
            return _latch_result(o_hat, "post-action observation flagged unreadable", observed_type=obs_type)
        if parsed.get("contradiction") is True:
            contradictions.append("post-action observation flagged contradiction=True")
        status_val = parsed.get("status")
        if isinstance(status_val, str) and status_val.upper() in _CONTRADICTION_STATUSES:
            contradictions.append(f"contradictory status {status_val!r}")
        err_code = parsed.get("error_code")
        if isinstance(err_code, str) and err_code in _UNREADABLE_ERROR_CODES:
            contradictions.append(f"unreadable error_code {err_code!r}")

        expected_keys = o_hat.get("expected_keys")
        if expected_keys is not None:
            missing_keys = [k for k in expected_keys if k not in parsed]
            if missing_keys:
                contradictions.append(f"missing expected keys: {missing_keys}")

        expected_status = o_hat.get("expected_status")
        if expected_status is not None:
            if "status" in parsed and parsed["status"] != expected_status:
                contradictions.append(f"status mismatch: got {parsed['status']!r}, expected {expected_status!r}")
            elif "returncode" in parsed and parsed["returncode"] != expected_status:
                contradictions.append(f"returncode mismatch: got {parsed['returncode']!r}, expected {expected_status!r}")
            elif "ok" in parsed and isinstance(expected_status, bool) and parsed["ok"] is not expected_status:
                contradictions.append(f"ok mismatch: got {parsed['ok']!r}, expected {expected_status!r}")
            elif "status" not in parsed and "returncode" not in parsed and "ok" not in parsed and strict_guard:
                contradictions.append(f"missing expected status field (expected {expected_status!r})")

        expected_sha = o_hat.get("expected_sha256")
        if expected_sha is not None:
            obs_sha = parsed.get("sha256") or parsed.get("draft_sha256") or parsed.get("result_sha256")
            if obs_sha != expected_sha:
                contradictions.append(f"digest mismatch: got {obs_sha!r}, expected {expected_sha!r}")

        expected_numeric = o_hat.get("expected_numeric")
        if isinstance(expected_numeric, dict):
            for key, hat_val in expected_numeric.items():
                if key not in parsed:
                    contradictions.append(f"missing predicted numeric field {key!r}")
                    continue
                obs_val = parsed[key]
                if not _is_finite_real(obs_val):
                    contradictions.append(f"non-finite or non-numeric observation for {key!r}: {obs_val!r}")
                    continue
                diff = float(obs_val) - float(hat_val)
                residual[key] = round(diff, 12)
    elif strict_guard:
        if not isinstance(parsed, (list, tuple)):
            return _latch_result(
                o_hat,
                f"post-action observation type {type(parsed).__name__} is unreadable for guarded mapping contract",
                observed_type=obs_type,
            )
        if o_hat.get("expected_keys") or o_hat.get("expected_numeric") or o_hat.get("expected_status") is not None:
            return _latch_result(
                o_hat,
                f"post-action observation type {type(parsed).__name__} cannot satisfy declared mapping expectations",
                observed_type=obs_type,
            )

    if contradictions:
        return _latch_result(
            o_hat,
            "; ".join(contradictions),
            observed_type=obs_type,
            contradictions=contradictions,
        )

    residual_norm = math.sqrt(math.fsum(v * v for v in residual.values())) if residual else 0.0
    if not math.isfinite(residual_norm):
        return _latch_result(o_hat, "non-finite sensory residual norm", observed_type=obs_type)
    within_tolerance = residual_norm <= float(numeric_tolerance) if residual else True

    return {
        "schema_version": str(o_hat.get("schema_version") or EFFERENCE_SCHEMA_VERSION),
        "prediction_id": str(o_hat.get("prediction_id") or ""),
        "target": str(o_hat.get("target") or ""),
        "action": str(o_hat.get("action") or ""),
        "ok": True,
        "latched": False,
        "latch_code": None,
        "state": "OBSERVED" if within_tolerance else "OBSERVED_WITH_RESIDUAL",
        "disposition": "continue",
        "retry_allowed": True,
        "observed_type": obs_type,
        "residual": residual,
        "residual_norm": round(residual_norm, 12),
        "contradictions": [],
        "reason": "post-action observation verified against o_hat"
        if within_tolerance
        else f"post-action observation verified with residual norm {residual_norm:.6g}",
        "authority_created": False,
    }


def latch_ask_text(*, target: str, action: str, prediction_id: str, reason: str) -> dict[str, str]:
    """Produce neutral factual ask prose for ``greg.asks.record()`` (zero urgency/manipulation triggers)."""
    return {
        "why_now": (
            f"Post-action observation for {target} ({action}) was unreadable or mismatched "
            f"prediction {prediction_id[:19]}; automatic retry is latched off ({EFFERENCE_UNREADABLE_LATCH}). "
            f"Observed detail: {reason[:240]}"
        ),
        "recommendation": "reconcile",
        "consequence_of_no_response": "the mission waits with automatic retry latched off; no further action is taken",
    }


def record_efference_pair(
    journal: Any,
    *,
    mission_id: str,
    o_hat: dict[str, Any],
    verification: dict[str, Any],
    key_prefix: list[Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[Any, Any]:
    """Record ``efference.predicted`` and ``efference.residual`` events on ``greg.journal.Journal``."""
    base_key = list(key_prefix) if key_prefix is not None else [mission_id, "efference", o_hat["prediction_id"]]
    extras = dict(extra or {})
    pred_payload = {**o_hat, "mission_id": mission_id, **extras}
    res_payload = {**verification, "mission_id": mission_id, **extras}
    pred_ev = journal.record(EFFERENCE_PREDICTED_EVENT, pred_payload, key=base_key + ["predicted"])
    res_ev = journal.record(EFFERENCE_RESIDUAL_EVENT, res_payload, key=base_key + ["residual"])
    return pred_ev, res_ev


# ---------------------------------------------------------------------------
# Deterministic Layer 1 Homeostatic & Anomaly Hooks (no daemon)
# ---------------------------------------------------------------------------


def iglewicz_hoaglin_gate(
    values: list[float] | tuple[float, ...],
    *,
    threshold: float = 3.5,
    candidate: float | None = None,
) -> dict[str, Any]:
    """Iglewicz-Hoaglin robust anomaly gate using modified Z-score ``0.6745 * (x - med) / MAD``."""
    if not _is_finite_real(threshold) or float(threshold) <= 0.0:
        raise ValueError("threshold must be a positive finite number")
    series = [float(x) for x in values if _is_finite_real(x)]
    if len(series) != len(values):
        return {
            "median": None,
            "mad": None,
            "scores": [],
            "outlier_indices": [],
            "candidate_score": None,
            "flagged": True,
            "mad_zero_flag": False,
            "threshold": float(threshold),
            "status": "UNRESOLVED_ABSTAIN",
            "reason": "non-finite value present in sample",
            "authority_created": False,
        }
    if len(series) < 3:
        return {
            "median": statistics.median(series) if series else None,
            "mad": None,
            "scores": [],
            "outlier_indices": [],
            "candidate_score": None,
            "flagged": False,
            "mad_zero_flag": False,
            "threshold": float(threshold),
            "status": "UNRESOLVED_ABSTAIN",
            "reason": "at least 3 observations required for robust MAD estimation",
            "authority_created": False,
        }

    med = float(statistics.median(series))
    abs_devs = [abs(x - med) for x in series]
    mad = float(statistics.median(abs_devs))
    thr = float(threshold)

    if mad == 0.0:
        outliers = [i for i, x in enumerate(series) if x != med]
        cand_flag = False
        cand_score = None
        if candidate is not None:
            if not _is_finite_real(candidate):
                cand_flag = True
            elif float(candidate) != med:
                cand_flag = True
            else:
                cand_score = 0.0
        flagged = bool(outliers) or cand_flag
        return {
            "median": med,
            "mad": 0.0,
            "scores": [0.0 if x == med else None for x in series],
            "outlier_indices": outliers,
            "candidate_score": cand_score,
            "flagged": flagged,
            "mad_zero_flag": True,
            "threshold": thr,
            "status": "CONTRADICTED" if flagged else "SUPPORTED",
            "reason": "MAD is zero; any deviation from constant baseline is flagged"
            if flagged
            else "MAD is zero and all observations match median",
            "authority_created": False,
        }

    scores = [0.6745 * (x - med) / mad for x in series]
    outliers = [i for i, z in enumerate(scores) if abs(z) > thr]
    cand_score = None
    cand_flag = False
    if candidate is not None:
        if not _is_finite_real(candidate):
            cand_flag = True
        else:
            cand_score = 0.6745 * (float(candidate) - med) / mad
            cand_flag = abs(cand_score) > thr
    flagged = bool(outliers) or cand_flag
    return {
        "median": round(med, 12),
        "mad": round(mad, 12),
        "scores": [round(z, 9) for z in scores],
        "outlier_indices": outliers,
        "candidate_score": round(cand_score, 9) if cand_score is not None else None,
        "flagged": flagged,
        "mad_zero_flag": False,
        "threshold": thr,
        "status": "CONTRADICTED" if flagged else "SUPPORTED",
        "reason": "modified Z-score exceeded threshold" if flagged else "within robust MAD envelope",
        "authority_created": False,
    }


def _vectorize_memetic(obj: Any) -> dict[str, float]:
    if isinstance(obj, str):
        tokens = _TOKEN_RE.findall(obj.lower())
        counts = Counter(tokens)
        return {k: float(v) for k, v in counts.items()}
    if isinstance(obj, (list, tuple)):
        if not all(_is_finite_real(v) for v in obj):
            raise ValueError("vector entries must be finite real numbers")
        return {f"d{i}": float(v) for i, v in enumerate(obj)}
    raise TypeError("memetic_entropy_guard expects str or numeric sequence")


def _shannon_entropy_bits(weights: dict[str, float]) -> float:
    pos = [abs(v) for v in weights.values() if abs(v) > 0.0]
    total = math.fsum(pos)
    if total <= 0.0:
        return 0.0
    return -math.fsum((v / total) * math.log2(v / total) for v in pos)


def memetic_entropy_guard(
    reference: str | list[float] | tuple[float, ...],
    candidate: str | list[float] | tuple[float, ...],
    *,
    max_drift: float = 0.35,
    min_cosine: float | None = None,
) -> dict[str, Any]:
    """Cosine-drift + Shannon-entropy voice-stability guard (e.g., for DALEOBANKS drafts)."""
    if not _is_finite_real(max_drift) or not 0.0 <= float(max_drift) <= 2.0:
        raise ValueError("max_drift must be in [0, 2]")
    ref_map = _vectorize_memetic(reference)
    cand_map = _vectorize_memetic(candidate)
    ref_norm = math.sqrt(math.fsum(v * v for v in ref_map.values()))
    cand_norm = math.sqrt(math.fsum(v * v for v in cand_map.values()))
    if ref_norm == 0.0 or cand_norm == 0.0:
        return {
            "cosine_similarity": None,
            "cosine_drift": None,
            "entropy_ref": round(_shannon_entropy_bits(ref_map), 9),
            "entropy_candidate": round(_shannon_entropy_bits(cand_map), 9),
            "entropy_delta": None,
            "drifted": True,
            "voice_stable": False,
            "max_drift": float(max_drift),
            "status": "UNRESOLVED_ABSTAIN",
            "reason": "empty or zero-norm reference/candidate representation",
            "authority_created": False,
        }

    shared_keys = set(ref_map) & set(cand_map)
    dot = math.fsum(ref_map[k] * cand_map[k] for k in shared_keys)
    cosine = max(-1.0, min(1.0, dot / (ref_norm * cand_norm)))
    drift = 1.0 - cosine
    h_ref = _shannon_entropy_bits(ref_map)
    h_cand = _shannon_entropy_bits(cand_map)
    h_delta = abs(h_cand - h_ref)

    effective_min_cos = float(min_cosine) if min_cosine is not None else (1.0 - float(max_drift))
    drifted = (drift > float(max_drift)) or (cosine < effective_min_cos)
    return {
        "cosine_similarity": round(cosine, 9),
        "cosine_drift": round(drift, 9),
        "entropy_ref": round(h_ref, 9),
        "entropy_candidate": round(h_cand, 9),
        "entropy_delta": round(h_delta, 9),
        "drifted": drifted,
        "voice_stable": not drifted,
        "max_drift": float(max_drift),
        "status": "CONTRADICTED" if drifted else "SUPPORTED",
        "reason": "cosine drift exceeded voice stability envelope" if drifted else "voice distribution stable",
        "authority_created": False,
    }


def algedonic_survival_bypass(
    *,
    severity: float,
    threshold: float = 0.85,
    signal: str,
    metric: str = "anomaly",
    detail: dict[str, Any] | None = None,
    stop_requested: bool = False,
) -> dict[str, Any]:
    """VSM System 5 Algedonic bypass: jump straight past L2/L3 smoothing on critical signal or STOP."""
    bad_sev = not _is_finite_real(severity)
    bad_thr = not _is_finite_real(threshold)
    triggered = bool(stop_requested) or bad_sev or bad_thr or (float(severity) >= float(threshold))
    return {
        "triggered": triggered,
        "channel": "vsm_s5_algedonic",
        "action": "STOP_AND_ESCALATE" if triggered else "NOMINAL",
        "disposition": "handoff" if triggered else "continue",
        "bypass_intermediate_layers": triggered,
        "stop_requested": bool(stop_requested),
        "severity": None if bad_sev else float(severity),
        "threshold": None if bad_thr else float(threshold),
        "signal": str(signal),
        "metric": str(metric),
        "detail": dict(detail or {}),
        "authority_created": False,
    }


# ---------------------------------------------------------------------------
# Thin Helper Wrappers over Existing L1 Genome Primitives
# ---------------------------------------------------------------------------


def cusum_check(
    stream: list[float],
    *,
    mu0: float,
    sigma: float,
    delta: float,
    arl0: float = 500.0,
) -> dict[str, Any]:
    """Delegate two-sided Page CUSUM change-point detection to ``control_b.cusum_solve``."""
    from greg.cognition.genomes.control_b import cusum_solve

    result = cusum_solve(
        {"stream": stream, "mu0": mu0, "sigma": sigma, "delta": delta, "arl0": arl0},
        budget={},
    )
    return {**result, "primitive": "basal.sensing.cusum_two_sided", "authority_created": False}


def nlms_predict_update(x: list[list[float]], y: list[float]) -> dict[str, Any]:
    """Delegate online normalised LMS prediction/update to ``basal_b.nlms_solve``."""
    from greg.cognition.genomes.basal_b import nlms_solve

    result = nlms_solve({"feature_stream": x, "target_stream": y}, budget={})
    return {**result, "primitive": "basal.learner.nlms", "authority_created": False}


def token_bucket_admit(
    request_times: list[float],
    request_values: list[float],
    *,
    token_rate: float,
    bucket_size: int,
) -> dict[str, Any]:
    """Delegate value-tiered token-bucket admission to ``basal_b.token_bucket_solve``."""
    from greg.cognition.genomes.basal_b import token_bucket_solve

    result = token_bucket_solve(
        {
            "request_times": request_times,
            "request_values": request_values,
            "token_rate": token_rate,
            "bucket_size": bucket_size,
        },
        budget={},
    )
    return {**result, "primitive": "basal.rate.value_tiered_token_bucket", "authority_created": False}


def hamming_secded_check(
    codewords: list[str],
    *,
    code: str = "secded_8_4",
    flip_probability: float = 0.01,
) -> dict[str, Any]:
    """Delegate Hamming/SECDED syndrome verification and repair to ``control_b.hamming_solve``."""
    from greg.cognition.genomes.control_b import hamming_solve

    result = hamming_solve(
        {"code": code, "codewords": codewords, "flip_probability": flip_probability},
        budget={},
    )
    return {**result, "primitive": "basal.repair.hamming_syndrome", "authority_created": False}


__all__ = [
    "EFFERENCE_ALGEDONIC_EVENT",
    "EFFERENCE_LATCHED_EVENT",
    "EFFERENCE_PREDICTED_EVENT",
    "EFFERENCE_RESIDUAL_EVENT",
    "EFFERENCE_SCHEMA_VERSION",
    "EFFERENCE_UNREADABLE_LATCH",
    "algedonic_survival_bypass",
    "cusum_check",
    "hamming_secded_check",
    "iglewicz_hoaglin_gate",
    "latch_ask_text",
    "memetic_entropy_guard",
    "nlms_predict_update",
    "predict_post_state",
    "record_efference_pair",
    "token_bucket_admit",
    "verify_post_state",
]
