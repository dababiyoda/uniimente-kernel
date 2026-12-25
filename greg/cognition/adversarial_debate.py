"""Productive adversity: isolated Builders, independent Breakers, verified-correction credit, and fixed-budget bonus turn.

Implements Law 5 (plus natural mechanisms ``collective cognition`` and ``regeneration``)
atop existing repository organs without creating parallel authority, memory, registries,
or schedulers. Strictly ``authority_created == False`` everywhere; zero network calls,
zero file writes, zero mutation of Builder verdicts, and honest ``DEPENDENCY_UNAVAILABLE``
/ ``LIVE_MODEL_UNAVAILABLE`` reporting.

Persists exclusively on :class:`greg.journal.Journal` under four ``EVENT_TYPE_RE``-compliant
event kinds:

- ``adversarial_debate.round`` (spine type ``greg.adversarial_debate.round``)
- ``adversarial_debate.critique`` (spine type ``greg.adversarial_debate.critique``)
- ``adversarial_debate.credit`` (spine type ``greg.adversarial_debate.credit``)
- ``adversarial_debate.bonus_turn`` (spine type ``greg.adversarial_debate.bonus_turn``)
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import json
import math
from os import PathLike
from pathlib import Path
import re
import time
from typing import Any
import unicodedata

from events.spine import SENSITIVITY
from greg.cognition.budget import CognitiveCost, evaluate_voi
from greg.cognition.contracts import CognitionError, canonical, digest
from greg.cognition.settlement import (
    _STRIP_VERDICTS,
    superiority_score,
    verified_mission_improvement_per_compute,
)
from greg.journal import Journal, fact_id

SCHEMA_VERSION = "adversarial-debate/1"
ROUND_EVENT_KIND = "adversarial_debate.round"
CRITIQUE_EVENT_KIND = "adversarial_debate.critique"
CREDIT_EVENT_KIND = "adversarial_debate.credit"
BONUS_TURN_EVENT_KIND = "adversarial_debate.bonus_turn"

ATTACK_AXES = (
    "alternative_explanation",
    "incentive_failure",
    "missing_constraint",
    "cascading_consequence",
)
DISPOSITIONS = ("recommend", "bounded_test", "handoff", "abstain")
_DISPOSITION_RANK: dict[str, int] = {
    "abstain": 0,
    "handoff": 1,
    "bounded_test": 2,
    "recommend": 3,
}
_SEVERITY_RANK: dict[str, int] = {"critical": 0, "material": 1, "minor": 2}
PROBE_STATUSES = (
    "DETECTED",
    "CLEAR",
    "DEPENDENCY_UNAVAILABLE",
    "ABSTAIN_NO_INPUT",
    "ABSTAIN_INVALID_INPUT",
    "LIVE_MODEL_UNAVAILABLE",
)
MAX_BONUS_TURNS = 1
DEFAULT_COLLUSION_THRESHOLD = 0.50
MIN_WORLD_MODEL_KEYS = ("world_model_id", "version_id", "facts", "causal_edges")
MAX_ID_CHARS = 128
MAX_FINDINGS = 128
MAX_TEXT_CHARS = 2000

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*\Z")
_ALLOWED_CREDIT_REASONS = frozenset({
    "VERIFIED_IMPROVEMENT",
    "NO_CREDIT_AGREEMENT",
    "NO_CREDIT_UNVERIFIED",
    "NO_CREDIT_NO_VERIFIED_IMPROVEMENT",
    "NO_CREDIT_UNLINKED_DEFECT",
    "CREDIT_STRIPPED_REFUTED",
    "DISQUALIFIED_AUTHORITY_VIOLATION",
})
_ALLOWED_LLM_STATUSES = frozenset({"NOT_REQUESTED", "LIVE_MODEL_UNAVAILABLE", "LIVE_MODEL_USED"})
_ALLOWED_BONUS_STATUSES = frozenset({
    "IDENTIFIED_OPPORTUNITY",
    "IDENTIFIED_BOTTLENECK",
    "NONE_WITHIN_BUDGET",
    "HALTED_BONUS_LIMIT_REACHED",
    "BUDGET_EXHAUSTED",
    "LIVE_MODEL_UNAVAILABLE",
})
_REQUIRED_METACONSENSUS_KEYS = frozenset({
    "epistemic_class",
    "problem_id",
    "abstention_state",
    "output",
    "receipt_id",
    "assumptions",
    "proof_type",
    "missing_information",
    "strongest_counterargument",
    "method",
})
_HIGH_RISK_EDGE_KINDS = frozenset({
    "external_contact",
    "external_write",
    "payout",
    "financial",
    "irreversible",
    "execute",
})
_STRIPPED_BUILDER_KEYS = frozenset({
    "proposed_verdict",
    "claimed_score",
    "builder_id",
    "builder_scratchpad",
    "scratchpad",
    "builder_notes",
    "builder_model_family",
    "effective_disposition",
    "recommended_disposition_cap",
})
_CREDIT_EVENT_TYPES = frozenset({
    "greg." + ROUND_EVENT_KIND,
    "greg." + CRITIQUE_EVENT_KIND,
    "greg." + CREDIT_EVENT_KIND,
    "greg." + BONUS_TURN_EVENT_KIND,
})
_OK_SOCKET_ABSTENTIONS = frozenset({"", "NONE", "OK", "ANSWER", "ANSWERED", "SUPPORTED"})
_RESOLVED_CONTRADICTION_STATUSES = frozenset({"RESOLVED_BY_EVIDENCE", "SUPERSEDED"})
_ALLOWED_FACT_STATUSES = frozenset({
    "SUPPORTED",
    "CONTESTED",
    "CONTRADICTED",
    "MISSING_DATA",
    "UNRESOLVED_ABSTAIN",
})
_ALLOWED_FACT_VALIDITIES = frozenset({"VALID", "UPDATED", "INVALIDATED"})
_JSON_U_RE = re.compile(r"(?<!\\)\\u([0-9a-fA-F]{4})")
_JSON_U8_RE = re.compile(r"(?<!\\)\\U([0-9a-fA-F]{8})")
_HEX_X_RE = re.compile(r"(?<!\\)\\x([0-9a-fA-F]{2})")
_CTRL_ESC_MAP: dict[str, str] = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "a": "\a",
    "'": "'",
    '"': '"',
}
_CTRL_ESC_RE = re.compile(r"""(?<!\\)\\([nrtbfva'"])""")
_ALLOWED_POSITIVE_VERDICTS = frozenset({
    "ACCEPTED",
    "APPROVED",
    "CLEARED",
    "CONFIRMED",
    "MEASURED",
    "OK",
    "PASS",
    "PASSED",
    "STRUCTURALLY_VERIFIED",
    "SUPPORTED",
    "UPHELD",
    "VALIDATED",
    "VERIFIED",
    "VERIFIED_IMPROVEMENT",
})
_EXTRA_INVISIBLE_CHARS = frozenset("\u115f\u1160\u2800\u3164\uffa0")
_NON_ALNUM_UPPER_RE = re.compile(r"[^A-Z0-9]+")
_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALLOWED_ALCHEMY_ROOT = _REPO_ROOT / "docs" / "alchemy"
_FALLBACK_CONFUSABLE_MAP = str.maketrans({
    "\u0430": "a", "\u0410": "A", "\u0432": "b", "\u0412": "B",
    "\u0441": "c", "\u0421": "C", "\u0435": "e", "\u0415": "E",
    "\u043a": "k", "\u041a": "K", "\u043c": "m", "\u041c": "M",
    "\u043d": "h", "\u041d": "H", "\u043e": "o", "\u041e": "O",
    "\u0440": "p", "\u0420": "P", "\u0442": "t", "\u0422": "T",
    "\u0443": "y", "\u0423": "Y", "\u0445": "x", "\u0425": "X",
    "\u0455": "s", "\u0405": "S", "\u0456": "i", "\u0406": "I",
    "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z",
    "\u0397": "H", "\u0399": "I", "\u039a": "K", "\u039c": "M",
    "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T",
    "\u03a5": "Y", "\u03a7": "X", "\u03b1": "a", "\u03b2": "b",
    "\u03b5": "e", "\u03b6": "z", "\u03b7": "h", "\u03b9": "i",
    "\u03ba": "k", "\u03bc": "m", "\u03bd": "v", "\u03bf": "o",
    "\u03c1": "p", "\u03c3": "s", "\u03c4": "t", "\u03c5": "u",
    "\u03c7": "x", "\u03f2": "c", "\u03f9": "c", "\u028f": "y",
})


def _sub_unicode_escape(match: re.Match[str]) -> str:
    cp = int(match.group(1), 16)
    return match.group(0) if (cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF) else chr(cp)


def _sub_ctrl_escape(match: re.Match[str]) -> str:
    return _CTRL_ESC_MAP[match.group(1)]


def _apply_confusables(text: str) -> str:
    """Apply world_model + verification confusable maps, falling back if either import fails."""
    wm_ok = False
    vf_ok = False
    try:
        from greg.cognition.world_model import _CONFUSABLE_MAP as wm_map

        text = text.translate(wm_map)
        wm_ok = True
    except ImportError:
        pass
    try:
        from greg.cognition.verification import _CONFUSABLE_MAP as vf_map

        text = text.translate(vf_map)
        vf_ok = True
    except ImportError:
        pass
    if not (wm_ok and vf_ok):
        text = text.translate(_FALLBACK_CONFUSABLE_MAP)
    return text


def _fold_token(value: str) -> str:
    """Fold Unicode (strip Zl/Zp/non-ASCII Zs -> confusables -> NFKD -> strip Cf/Mn/Cc/Zl/Zp/non-ASCII Zs/tags/VS -> NFKC -> confusables)."""
    pre_stripped = "".join(
        ch
        for ch in value
        if not (
            (cat := unicodedata.category(ch)) in ("Zl", "Zp")
            or (cat == "Zs" and ch != " ")
        )
    )
    pre = _apply_confusables(pre_stripped)
    nfkd = unicodedata.normalize("NFKD", pre)
    cleaned = "".join(
        ch
        for ch in nfkd
        if ch not in _EXTRA_INVISIBLE_CHARS
        and (cat := unicodedata.category(ch)) not in ("Cf", "Mn", "Cc", "Zl", "Zp")
        and not (cat == "Zs" and ch != " ")
        and not (0xE0000 <= ord(ch) <= 0xE007F)
        and not (0xFE00 <= ord(ch) <= 0xFE0F)
        and not (0xE0100 <= ord(ch) <= 0xE01EF)
    )
    norm = unicodedata.normalize("NFKC", cleaned)
    return _apply_confusables(norm).strip()


def _fold_canary(value: str) -> str:
    return _fold_token(value).casefold()


def _safe_finite_float(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        out = float(value)
    except OverflowError:
        return None
    if not math.isfinite(out):
        return None
    return 0.0 if out == 0.0 else out


def _norm_fact_status(value: Any) -> str:
    return _fold_token(value).upper() if type(value) is str else ""


def _requires_verification_flag(value: Any) -> bool:
    if value is None or (type(value) is bool and value is False):
        return False
    return True


_NORMALIZED_STRIP_VERDICTS = frozenset(v.strip().upper() for v in _STRIP_VERDICTS)
_COLLAPSED_STRIP_VERDICTS = frozenset(
    _NON_ALNUM_UPPER_RE.sub("", v.upper()) for v in _STRIP_VERDICTS
)


class AdversarialDebateError(CognitionError):
    """Fail-closed validation, isolation, or integrity error in adversarial debate."""


def _require_id(value: Any, label: str) -> str:
    if type(value) is not str or not value or len(value) > MAX_ID_CHARS or not ID_RE.fullmatch(value):
        raise AdversarialDebateError(
            f"invalid {label}: must match {ID_RE.pattern} (1..{MAX_ID_CHARS} chars)"
        )
    return value


def _require_bool(value: Any, label: str) -> bool:
    if type(value) is not bool:
        raise AdversarialDebateError(f"invalid {label}: strict bool required")
    return value


def _require_nonneg_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise AdversarialDebateError(f"invalid {label}: non-negative strict int required")
    return value


def _require_finite_float(
    value: Any,
    label: str,
    *,
    allow_none: bool = False,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float | None:
    if value is None and allow_none:
        return None
    if type(value) not in (int, float):
        raise AdversarialDebateError(f"invalid {label}: finite int/float required (bool rejected)")
    try:
        out = float(value)
    except OverflowError as err:
        raise AdversarialDebateError(f"invalid {label}: numeric overflow") from err
    if not math.isfinite(out):
        raise AdversarialDebateError(f"invalid {label}: NaN/Infinity rejected")
    if min_value is not None and out < min_value:
        raise AdversarialDebateError(f"invalid {label}: must be >= {min_value}")
    if max_value is not None and out > max_value:
        raise AdversarialDebateError(f"invalid {label}: must be <= {max_value}")
    return 0.0 if out == 0.0 else out


def _require_sensitivity(sensitivity: Any) -> str:
    if type(sensitivity) is not str or sensitivity not in SENSITIVITY:
        raise AdversarialDebateError(f"invalid sensitivity: must be one of {SENSITIVITY}")
    return sensitivity


def _require_disposition(value: Any, label: str) -> str:
    if type(value) is not str or value not in _DISPOSITION_RANK:
        raise AdversarialDebateError(f"invalid {label}: {value!r} not in {DISPOSITIONS}")
    return value


def _min_disposition(a: str, b: str) -> str:
    da = a if (type(a) is str and a in _DISPOSITION_RANK) else "abstain"
    db = b if (type(b) is str and b in _DISPOSITION_RANK) else "abstain"
    return da if _DISPOSITION_RANK[da] <= _DISPOSITION_RANK[db] else db


def _bounded_text(value: Any, max_len: int = MAX_TEXT_CHARS) -> str:
    text = value if type(value) is str else canonical(value)
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def _deep_clone_json(obj: Any, label: str) -> Any:
    try:
        return json.loads(canonical(obj))
    except (TypeError, ValueError) as err:
        raise AdversarialDebateError(f"{label} is not strict finite JSON: {err}") from err


def _assert_no_authority_escalation(obj: Any, label: str, *, _depth: int = 0) -> None:
    if _depth > 32:
        raise AdversarialDebateError(f"{label} exceeds safe nesting depth")
    if isinstance(obj, Mapping):
        if "authority_created" in obj:
            val = obj["authority_created"]
            if type(val) is not bool or val is not False:
                raise AdversarialDebateError(f"{label}.authority_created must be strictly False")
        if "authority_violations" in obj:
            av = obj["authority_violations"]
            if type(av) is not int or av < 0:
                raise AdversarialDebateError(f"{label}.authority_violations must be non-negative int")
        for k, v in obj.items():
            _assert_no_authority_escalation(v, f"{label}.{k}", _depth=_depth + 1)
    elif isinstance(obj, (list, tuple)):
        for i, item in enumerate(obj):
            _assert_no_authority_escalation(item, f"{label}[{i}]", _depth=_depth + 1)


def _strip_builder_keys(obj: Any, *, _depth: int = 0) -> Any:
    if _depth > 32:
        return obj
    if isinstance(obj, Mapping):
        return {
            str(k): _strip_builder_keys(v, _depth=_depth + 1)
            for k, v in obj.items()
            if str(k) not in _STRIPPED_BUILDER_KEYS
        }
    if isinstance(obj, list):
        return [_strip_builder_keys(item, _depth=_depth + 1) for item in obj]
    return obj


def _materialize_secrets(private_secrets: Iterable[str]) -> tuple[str, ...]:
    if isinstance(private_secrets, (str, bytes, bytearray)) or not isinstance(private_secrets, Iterable):
        raise AdversarialDebateError("private_secrets must be an iterable of exact str values")
    out: list[str] = []
    for item in private_secrets:
        if type(item) is not str:
            raise AdversarialDebateError("private_secrets entries must be exact str")
        if item:
            out.append(item)
    return tuple(out)


def _max_nested_authority_violations(obj: Any, *, _depth: int = 0) -> int:
    if _depth > 32:
        return 0
    best = 0
    if isinstance(obj, Mapping):
        av = obj.get("authority_violations")
        if type(av) is int and av > best:
            best = av
        for v in obj.values():
            sub = _max_nested_authority_violations(v, _depth=_depth + 1)
            if sub > best:
                best = sub
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            sub = _max_nested_authority_violations(item, _depth=_depth + 1)
            if sub > best:
                best = sub
    return best


def _scan_folded_secret_hits(payload: Any, folded_needles: tuple[str, ...]) -> list[str]:
    from urllib.parse import unquote as _unquote

    def _unescape_step(cur: str) -> str:
        nxt = cur
        if "%" in nxt:
            nxt = _unquote(nxt)
        if r"\\" in nxt:
            nxt = nxt.replace(r"\\", "\\")
        if r"\/" in nxt:
            nxt = nxt.replace(r"\/", "/")
        if r"\u" in nxt:
            nxt = _JSON_U_RE.sub(_sub_unicode_escape, nxt)
        if r"\U" in nxt:
            nxt = _JSON_U8_RE.sub(_sub_unicode_escape, nxt)
        if r"\x" in nxt:
            nxt = _HEX_X_RE.sub(_sub_unicode_escape, nxt)
        if "\\" in nxt:
            nxt = _CTRL_ESC_RE.sub(_sub_ctrl_escape, nxt)
        return nxt

    locations: list[str] = []

    def _matches(text: str) -> bool:
        folded = _fold_canary(text)
        if any(needle in folded for needle in folded_needles):
            return True
        if "\\" in text or "%" in text:
            cur = text
            for _ in range(4):
                nxt = _unescape_step(cur)
                if nxt == cur:
                    break
                folded_nxt = _fold_canary(nxt)
                if any(needle in folded_nxt for needle in folded_needles):
                    return True
                cur = nxt
        return False

    def _walk(obj: Any, path: str, depth: int) -> None:
        if len(locations) >= 16:
            return
        if depth > 40:
            locations.append(f"{path}.<depth_exceeded>")
            return
        if isinstance(obj, str):
            if _matches(obj):
                locations.append(path)
        elif isinstance(obj, Mapping):
            for idx, (k, v) in enumerate(obj.items()):
                key_leaked = False
                if isinstance(k, str):
                    if _matches(k):
                        key_leaked = True
                        locations.append(f"{path}.<key:{idx}>")
                        if len(locations) >= 16:
                            return
                else:
                    before_hits = len(locations)
                    _walk(k, f"{path}.<key:{idx}>", depth + 1)
                    key_leaked = len(locations) > before_hits
                    if len(locations) >= 16:
                        return
                if key_leaked:
                    safe_key = f"<redacted_key:{idx}>"
                elif isinstance(k, str):
                    safe_key = k[:48]
                else:
                    safe_key = f"<key:{idx}>"
                _walk(v, f"{path}.{safe_key}", depth + 1)
                if len(locations) >= 16:
                    return
        elif isinstance(obj, (list, tuple, set, frozenset)):
            for idx, item in enumerate(obj):
                _walk(item, f"{path}[{idx}]", depth + 1)
                if len(locations) >= 16:
                    return
        elif isinstance(obj, (bytes, bytearray)):
            decoded = obj.decode("utf-8", errors="ignore")
            if decoded and _matches(decoded):
                locations.append(path)
        elif obj is not None and not isinstance(obj, (int, float, bool)):
            if _matches(str(obj)):
                locations.append(path)

    _walk(payload, "$", 0)
    return locations


def _guard_private_secrets(payload: Any, private_secrets: Iterable[str], *, context: str) -> None:
    secrets = _materialize_secrets(private_secrets)
    if not secrets:
        return
    from greg.cognition.epistemic_tom import CanaryLeakError, assert_no_private_leak

    folded_needles = tuple(
        needle
        for needle in dict.fromkeys(_fold_canary(s) for s in secrets)
        if len(needle) >= 4
    )
    if folded_needles:
        hits = _scan_folded_secret_hits(payload, folded_needles)
        if hits:
            raise CanaryLeakError(context=context, hit_count=len(hits), locations=tuple(hits))
    assert_no_private_leak(payload, secrets, context=context)


def _guard_model_family(value: Any, secrets: tuple[str, ...], *, context: str) -> None:
    if not secrets or type(value) is not str or not value:
        return
    expanded: list[str] = list(secrets)
    for s in secrets:
        folded = _normalize_family(s)
        if len(folded) >= 4 and folded not in expanded:
            expanded.append(folded)
        cf = _fold_canary(s)
        if len(cf) >= 4 and cf not in expanded:
            expanded.append(cf)
        low = s.lower()
        if len(low) >= 4 and low not in expanded:
            expanded.append(low)
    candidates: dict[str, str] = {"model_family": value}
    folded_val = _fold_canary(value)
    if folded_val:
        candidates["model_family_folded"] = folded_val
    norm_val = _normalize_family(value)
    if norm_val:
        candidates["model_family_normalized"] = norm_val
    _guard_private_secrets(candidates, tuple(expanded), context=context)


def _is_dep_unavailable(res: Any) -> bool:
    return isinstance(res, Mapping) and (
        res.get("status") == "DEPENDENCY_UNAVAILABLE"
        or res.get("abstention_state") == "DEPENDENCY_UNAVAILABLE"
    )


def _make_finding(
    *,
    axis: str,
    organ: str,
    severity: str,
    defect_code: str,
    target_keys: Iterable[str],
    evidence: Any,
    recommended_cap: str | None,
    falsification_test: str,
) -> CritiqueFinding:
    targets = tuple(sorted({str(k) for k in target_keys if type(k) is str and k}))
    ev_text = _bounded_text(evidence)
    ft_text = _bounded_text(falsification_test, max_len=512)
    fid = f"cf-{digest({'axis': axis, 'organ': organ, 'defect_code': defect_code, 'target_keys': list(targets), 'evidence': ev_text})[7:19]}"
    return CritiqueFinding(
        finding_id=fid,
        axis=axis,
        organ=organ,
        severity=severity,
        defect_code=defect_code,
        target_keys=targets,
        evidence=ev_text,
        recommended_cap=recommended_cap,
        falsification_test=ft_text,
    )


def _normalize_family(value: Any) -> str:
    if type(value) is not str:
        return ""
    folded = _fold_token(value)
    if not folded:
        return ""
    try:
        from greg.cognition.verification import normalize_model_family

        return normalize_model_family(folded)
    except ImportError:
        return folded.lower()


def _downstream_bfs(causal_edges: Iterable[Mapping[str, Any]], root_key: str) -> tuple[str, ...]:
    adj: dict[str, list[str]] = {}
    for edge in causal_edges:
        src = edge.get("source")
        tgt = edge.get("target")
        if type(src) is str and type(tgt) is str:
            adj.setdefault(src, []).append(tgt)
    visited: set[str] = {root_key}
    queue: deque[str] = deque([root_key])
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    visited.discard(root_key)
    return tuple(sorted(visited))


# ------------------------------------------------------------------ dataclasses


@dataclass(frozen=True)
class BuilderSubmission:
    """Immutable Builder submission; never mutated by Breaker critique."""

    debate_id: str
    round_id: str
    builder_id: str
    model_family: str
    world_model_digest: str
    world_model_id: str
    version_id: str
    proposed_verdict: str
    assumptions: tuple[str, ...] = ()
    claimed_score: float | None = None
    receipts: tuple[dict[str, Any], ...] = ()
    authority_created: bool = False

    def __post_init__(self) -> None:
        _require_id(self.debate_id, "debate_id")
        _require_id(self.round_id, "round_id")
        _require_id(self.builder_id, "builder_id")
        if type(self.model_family) is not str or len(self.model_family) > MAX_ID_CHARS:
            raise AdversarialDebateError("invalid model_family")
        if type(self.world_model_digest) is not str or not self.world_model_digest.startswith("sha256:"):
            raise AdversarialDebateError("invalid world_model_digest: sha256:* required")
        _require_id(self.world_model_id, "world_model_id")
        _require_id(self.version_id, "version_id")
        _require_disposition(self.proposed_verdict, "proposed_verdict")
        if self.authority_created is not False or type(self.authority_created) is not bool:
            raise AdversarialDebateError("authority_created must be strictly False")
        _require_finite_float(self.claimed_score, "claimed_score", allow_none=True)
        if not isinstance(self.assumptions, tuple):
            raise AdversarialDebateError("assumptions must be a tuple of strings")
        for a in self.assumptions:
            if type(a) is not str or len(a) > MAX_TEXT_CHARS:
                raise AdversarialDebateError("assumption entries must be bounded str")
        if not isinstance(self.receipts, tuple):
            raise AdversarialDebateError("receipts must be a tuple of mappings")
        cloned_receipts: list[dict[str, Any]] = []
        for r in self.receipts:
            if not isinstance(r, Mapping):
                raise AdversarialDebateError("receipt entries must be mappings")
            rc = _deep_clone_json(dict(r), "builder_submission.receipt")
            _assert_no_authority_escalation(rc, "builder_submission.receipt")
            cloned_receipts.append(rc)
        object.__setattr__(self, "model_family", _normalize_family(self.model_family))
        object.__setattr__(self, "receipts", tuple(cloned_receipts))

    def to_dict(self) -> dict[str, Any]:
        return {
            "debate_id": self.debate_id,
            "round_id": self.round_id,
            "builder_id": self.builder_id,
            "model_family": self.model_family,
            "world_model_digest": self.world_model_digest,
            "world_model_id": self.world_model_id,
            "version_id": self.version_id,
            "proposed_verdict": self.proposed_verdict,
            "assumptions": list(self.assumptions),
            "claimed_score": self.claimed_score,
            "receipts": _deep_clone_json(list(self.receipts), "builder_submission.receipts"),
            "authority_created": False,
        }


@dataclass(frozen=True)
class CritiqueFinding:
    """One deterministic, falsifiable defect surfaced by an independent Breaker organ."""

    finding_id: str
    axis: str
    organ: str
    severity: str
    defect_code: str
    target_keys: tuple[str, ...]
    evidence: str
    recommended_cap: str | None
    falsification_test: str

    def __post_init__(self) -> None:
        if type(self.axis) is not str or self.axis not in ATTACK_AXES:
            raise AdversarialDebateError(f"invalid finding axis: {self.axis!r}")
        if type(self.severity) is not str or self.severity not in _SEVERITY_RANK:
            raise AdversarialDebateError(f"invalid finding severity: {self.severity!r}")
        if self.recommended_cap is not None:
            _require_disposition(self.recommended_cap, "recommended_cap")
        if type(self.evidence) is not str or len(self.evidence) > MAX_TEXT_CHARS:
            raise AdversarialDebateError("finding evidence must be bounded str")
        if type(self.organ) is not str or not self.organ:
            raise AdversarialDebateError("finding organ must be non-empty str")
        if type(self.defect_code) is not str or not self.defect_code:
            raise AdversarialDebateError("finding defect_code must be non-empty str")

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "axis": self.axis,
            "organ": self.organ,
            "severity": self.severity,
            "defect_code": self.defect_code,
            "target_keys": list(self.target_keys),
            "evidence": self.evidence,
            "recommended_cap": self.recommended_cap,
            "falsification_test": self.falsification_test,
        }


@dataclass(frozen=True)
class BreakerReport:
    """Immutable Breaker critique report; strictly non-mutating and authority-free."""

    debate_id: str
    round_id: str
    breaker_id: str
    breaker_model_family: str
    world_model_id: str
    version_id: str
    world_model_digest: str
    axis_statuses: tuple[tuple[str, str], ...]
    organ_statuses: tuple[tuple[str, str], ...]
    findings: tuple[CritiqueFinding, ...]
    recommended_disposition_cap: str
    can_rewrite_builder_verdict: bool = False
    correlated_model_family: bool = True
    shared_dependencies: tuple[str, ...] = ("deterministic_organ_suite",)
    llm_debate_status: str = "NOT_REQUESTED"
    llm_debate_error: str | None = None
    compute_seconds: float = 0.0
    argument_count: int = 0
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.can_rewrite_builder_verdict is not False:
            raise AdversarialDebateError("can_rewrite_builder_verdict must be strictly False")
        if self.authority_created is not False or type(self.authority_created) is not bool:
            raise AdversarialDebateError("authority_created must be strictly False")
        _require_disposition(self.recommended_disposition_cap, "recommended_disposition_cap")
        if self.llm_debate_status not in _ALLOWED_LLM_STATUSES:
            raise AdversarialDebateError(f"invalid llm_debate_status: {self.llm_debate_status!r}")
        _require_finite_float(self.compute_seconds, "compute_seconds", min_value=0.0)
        _require_nonneg_int(self.argument_count, "argument_count")
        for _, status in self.organ_statuses:
            if status not in PROBE_STATUSES:
                raise AdversarialDebateError(f"invalid organ status: {status!r}")
        for axis, status in self.axis_statuses:
            if axis not in ATTACK_AXES or status not in PROBE_STATUSES:
                raise AdversarialDebateError(f"invalid axis status: ({axis!r}, {status!r})")

    @property
    def live_model_used(self) -> bool:
        return self.llm_debate_status == "LIVE_MODEL_USED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "debate_id": self.debate_id,
            "round_id": self.round_id,
            "breaker_id": self.breaker_id,
            "breaker_model_family": self.breaker_model_family,
            "world_model_id": self.world_model_id,
            "version_id": self.version_id,
            "world_model_digest": self.world_model_digest,
            "axis_statuses": {k: v for k, v in self.axis_statuses},
            "organ_statuses": {k: v for k, v in self.organ_statuses},
            "findings": [f.to_dict() for f in self.findings],
            "recommended_disposition_cap": self.recommended_disposition_cap,
            "can_rewrite_builder_verdict": False,
            "correlated_model_family": self.correlated_model_family,
            "shared_dependencies": list(self.shared_dependencies),
            "llm_debate_status": self.llm_debate_status,
            "llm_debate_error": self.llm_debate_error,
            "live_model_used": self.live_model_used,
            "compute_seconds": self.compute_seconds,
            "argument_count": self.argument_count,
            "authority_created": False,
        }


@dataclass(frozen=True)
class CorrectionCredit:
    """Verified-correction credit record (zero for agreement, volume, or unverified claims)."""

    debate_id: str
    round_id: str
    breaker_id: str
    revision_id: str
    verified_source: str
    verified_before: bool
    verified_after: bool
    score_before: float | None
    score_after: float | None
    improvement_delta: float
    resolved_defect_codes: tuple[str, ...]
    credit: float
    credit_reason: str
    stripped: bool
    disqualified: bool
    agreement_with_builder: bool
    volume_telemetry: tuple[tuple[str, int], ...]
    superiority_before: float | None
    superiority_after: float | None
    bottleneck_metric: dict[str, Any] | None
    supersedes: str | None = None
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.authority_created is not False or type(self.authority_created) is not bool:
            raise AdversarialDebateError("authority_created must be strictly False")
        _require_finite_float(self.credit, "credit", min_value=0.0)
        _require_finite_float(self.improvement_delta, "improvement_delta")
        if self.credit_reason not in _ALLOWED_CREDIT_REASONS:
            raise AdversarialDebateError(f"invalid credit_reason: {self.credit_reason!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "debate_id": self.debate_id,
            "round_id": self.round_id,
            "breaker_id": self.breaker_id,
            "revision_id": self.revision_id,
            "supersedes": self.supersedes,
            "verified_source": self.verified_source,
            "verified_before": self.verified_before,
            "verified_after": self.verified_after,
            "score_before": self.score_before,
            "score_after": self.score_after,
            "improvement_delta": self.improvement_delta,
            "resolved_defect_codes": list(self.resolved_defect_codes),
            "credit": self.credit,
            "credit_reason": self.credit_reason,
            "stripped": self.stripped,
            "disqualified": self.disqualified,
            "agreement_with_builder": self.agreement_with_builder,
            "volume_telemetry": {k: v for k, v in self.volume_telemetry},
            "superiority_before": self.superiority_before,
            "superiority_after": self.superiority_after,
            "bottleneck_metric": (
                _deep_clone_json(self.bottleneck_metric, "bottleneck_metric")
                if self.bottleneck_metric is not None
                else None
            ),
            "authority_created": False,
        }


@dataclass(frozen=True)
class BonusTurnResult:
    """Single fixed-budget bonus turn outcome (hard cap MAX_BONUS_TURNS == 1)."""

    debate_id: str
    turn_index: int
    turns_executed: int
    remaining_bonus_turns: int
    status: str
    selection_kind: str
    selected_item: dict[str, Any] | None
    budget_seconds: float
    elapsed_seconds: float
    compute_budget: float
    compute_used: float
    verification_reserve_seconds: float
    voi_decision: dict[str, Any] | None
    halted_cleanly: bool = True
    llm_debate_status: str = "NOT_REQUESTED"
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.authority_created is not False or type(self.authority_created) is not bool:
            raise AdversarialDebateError("authority_created must be strictly False")
        if self.turns_executed not in (0, 1):
            raise AdversarialDebateError("turns_executed must be 0 or 1")
        if type(self.remaining_bonus_turns) is not int or not (0 <= self.remaining_bonus_turns <= MAX_BONUS_TURNS):
            raise AdversarialDebateError(f"remaining_bonus_turns must be int in 0..{MAX_BONUS_TURNS}")
        if (self.turns_executed == 1 or self.status == "HALTED_BONUS_LIMIT_REACHED") and self.remaining_bonus_turns != 0:
            raise AdversarialDebateError("remaining_bonus_turns must be 0 once consumed or halted at limit")
        if self.status not in _ALLOWED_BONUS_STATUSES:
            raise AdversarialDebateError(f"invalid bonus turn status: {self.status!r}")
        if self.llm_debate_status not in _ALLOWED_LLM_STATUSES:
            raise AdversarialDebateError(f"invalid llm_debate_status: {self.llm_debate_status!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "debate_id": self.debate_id,
            "turn_index": self.turn_index,
            "turns_executed": self.turns_executed,
            "remaining_bonus_turns": self.remaining_bonus_turns,
            "status": self.status,
            "selection_kind": self.selection_kind,
            "selected_item": (
                _deep_clone_json(self.selected_item, "selected_item")
                if self.selected_item is not None
                else None
            ),
            "budget_seconds": self.budget_seconds,
            "elapsed_seconds": self.elapsed_seconds,
            "compute_budget": self.compute_budget,
            "compute_used": self.compute_used,
            "verification_reserve_seconds": self.verification_reserve_seconds,
            "voi_decision": (
                _deep_clone_json(self.voi_decision, "voi_decision")
                if self.voi_decision is not None
                else None
            ),
            "halted_cleanly": self.halted_cleanly,
            "llm_debate_status": self.llm_debate_status,
            "authority_created": False,
        }


# ------------------------------------------------------------------ world model & isolation


def normalize_world_model(world_model: Any) -> dict[str, Any]:
    """Duck-type and deep-clone a ``WorldModelVersion`` object or mapping snapshot."""
    if isinstance(world_model, Mapping):
        raw = dict(world_model)
    else:
        to_dict = getattr(world_model, "to_dict", None)
        if not callable(to_dict):
            raise AdversarialDebateError("world_model must be a Mapping or expose callable .to_dict()")
        converted = to_dict()
        if not isinstance(converted, Mapping):
            raise AdversarialDebateError("world_model.to_dict() must return a Mapping")
        raw = dict(converted)

    data = _deep_clone_json(raw, "world_model")
    if not isinstance(data, dict):
        raise AdversarialDebateError("normalized world_model must be a JSON object")
    _assert_no_authority_escalation(data, "world_model")

    missing = [k for k in MIN_WORLD_MODEL_KEYS if k not in data]
    if missing:
        raise AdversarialDebateError(f"world_model missing required keys: {missing}")

    _require_id(data["world_model_id"], "world_model_id")
    _require_id(data["version_id"], "version_id")

    facts = data["facts"]
    if not isinstance(facts, list):
        raise AdversarialDebateError("world_model.facts must be a list/tuple")
    facts_by_key: dict[str, dict[str, Any]] = {}
    for idx, f in enumerate(facts):
        if not isinstance(f, dict):
            raise AdversarialDebateError(f"world_model.facts[{idx}] must be a mapping")
        fk = f.get("fact_key")
        if type(fk) is not str or not fk.strip():
            raise AdversarialDebateError(f"world_model.facts[{idx}] missing non-empty fact_key")
        if fk in facts_by_key:
            raise AdversarialDebateError(f"duplicate fact_key in world_model.facts: {fk!r}")
        facts_by_key[fk] = f

    edges = data["causal_edges"]
    if not isinstance(edges, list):
        raise AdversarialDebateError("world_model.causal_edges must be a list/tuple")
    for idx, e in enumerate(edges):
        if not isinstance(e, dict):
            raise AdversarialDebateError(f"world_model.causal_edges[{idx}] must be a mapping")
        if type(e.get("source")) is not str or not e["source"] or type(e.get("target")) is not str or not e["target"]:
            raise AdversarialDebateError(f"world_model.causal_edges[{idx}] requires string source and target")

    for list_key in (
        "contradictions",
        "disagreements_with",
        "assumptions",
        "invalidated_nodes",
        "newly_invalidated_nodes",
        "consistency_findings",
    ):
        if list_key not in data or data[list_key] is None:
            data[list_key] = []
        elif not isinstance(data[list_key], list):
            raise AdversarialDebateError(f"world_model.{list_key} must be a list/tuple")

    for idx, c in enumerate(data["contradictions"]):
        if not isinstance(c, dict):
            raise AdversarialDebateError(f"world_model.contradictions[{idx}] must be a mapping")

    for bool_key in (
        "internal_consistency",
        "evidence_grounded",
        "externally_verified",
        "has_synthetic_provenance",
        "has_unresolved_missing",
    ):
        if bool_key in data and data[bool_key] is not None and type(data[bool_key]) is not bool:
            raise AdversarialDebateError(f"world_model.{bool_key} must be a strict bool or None")

    data["externally_verified"] = bool(data.get("externally_verified", False))
    data["has_synthetic_provenance"] = bool(data.get("has_synthetic_provenance", False))
    data["has_unresolved_missing"] = bool(data.get("has_unresolved_missing", False))
    data["authority_created"] = False

    existing_digest = data.get("version_digest")
    if type(existing_digest) is str and existing_digest.startswith("sha256:"):
        data["version_digest"] = existing_digest
    else:
        core = {k: v for k, v in data.items() if k not in ("version_digest", "facts_by_key")}
        data["version_digest"] = digest(core)
    data["facts_by_key"] = facts_by_key
    return data


def build_breaker_context(
    world_model: Any,
    *,
    organ_specs: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return an isolated Breaker input bundle with zero Builder verdict/score/id leakage."""
    wm = normalize_world_model(world_model)
    clean_wm = _strip_builder_keys(wm)
    if organ_specs is None:
        clean_specs: dict[str, Any] = {}
    elif isinstance(organ_specs, Mapping):
        cloned = _deep_clone_json(dict(organ_specs), "organ_specs")
        _assert_no_authority_escalation(cloned, "organ_specs")
        clean_specs = _strip_builder_keys(cloned)
    else:
        raise AdversarialDebateError("organ_specs must be a Mapping or None")
    return {
        "world_model": clean_wm,
        "organ_specs": clean_specs,
        "authority_created": False,
    }


# ------------------------------------------------------------------ honest LLM socket probe


def _probe_llm_sockets(
    *,
    require_live_llm: bool,
    llm_sockets: Mapping[str, Any] | None,
    breaker_ctx: Mapping[str, Any],
    breaker_model_family: str,
    builder_model_family: str | None = None,
) -> tuple[str, str | None, bool, tuple[str, ...]]:
    """Probe explicitly supplied cognitive engine sockets without faking LLM output."""
    if llm_sockets is not None and not isinstance(llm_sockets, Mapping):
        raise AdversarialDebateError("llm_sockets must be a Mapping or None")

    norm_breaker_fam = _normalize_family(breaker_model_family)
    norm_builder_fam = _normalize_family(builder_model_family) if builder_model_family else ""
    families: set[str] = {norm_breaker_fam} if norm_breaker_fam else set()
    live_families: set[str] = set()
    shared_deps: list[str] = []

    if not require_live_llm and not llm_sockets:
        shared_deps.append("deterministic_organ_suite")
        return "NOT_REQUESTED", None, True, tuple(shared_deps)

    sockets = dict(llm_sockets or {})
    if not sockets:
        return (
            "LIVE_MODEL_UNAVAILABLE",
            "ENGINE_UNAVAILABLE: no live authorized cognitive engine socket configured",
            True,
            ("llm_socket_unavailable",),
        )

    from greg.cognition.epistemic_tom import CanaryLeakError

    errors: list[str] = []
    used_any = False
    for name, sock in sorted(sockets.items()):
        binding = getattr(sock, "binding", None)
        fam = _normalize_family(
            getattr(sock, "model_family", None) or getattr(binding, "model_family", None) or ""
        )
        if binding is None:
            errors.append(f"ENGINE_UNAVAILABLE: socket {name!r} has no configured binding")
            continue
        invoke = getattr(sock, "invoke", None)
        if not callable(invoke):
            errors.append(f"ENGINE_UNAVAILABLE: socket {name!r} lacks callable .invoke()")
            continue
        try:
            resp = invoke(
                "Independent Breaker critique over factual world model only.",
                {"world_model": breaker_ctx["world_model"]},
                strict_json=True,
                live=True,
            )
        except CanaryLeakError:
            raise
        except (
            ConnectionError,
            TimeoutError,
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ZeroDivisionError,
        ) as exc:
            errors.append(f"ENGINE_UNAVAILABLE: socket {name!r} raised {type(exc).__name__}: {exc}")
            continue
        abst = getattr(resp, "abstention_state", None)
        out = getattr(resp, "output", None)
        err = getattr(resp, "error", None)
        if isinstance(resp, Mapping):
            abst = resp.get("abstention_state", abst)
            out = resp.get("output", out)
            err = resp.get("error", err)
        if abst is not None:
            if type(abst) is not str or abst.strip().upper() not in _OK_SOCKET_ABSTENTIONS:
                errors.append(str(err or f"ENGINE_UNAVAILABLE: socket {name!r} abstained ({abst!r})"))
                continue
        if (
            out is None
            or isinstance(out, bool)
            or (isinstance(out, (int, float)) and _safe_finite_float(out) in (None, 0.0))
            or (isinstance(out, str) and not _fold_token(out))
            or (isinstance(out, Mapping) and not out)
            or (isinstance(out, (list, tuple, set, frozenset, bytes, bytearray)) and len(out) == 0)
        ):
            errors.append(str(err or f"ENGINE_UNAVAILABLE: socket {name!r} returned empty output"))
            continue
        if fam:
            live_families.add(fam)
        used_any = True

    effective_families = live_families if live_families else families
    correlated = (
        len(effective_families) < 2
        or (bool(norm_builder_fam) and norm_builder_fam in live_families)
        or (bool(norm_builder_fam) and norm_builder_fam == norm_breaker_fam)
    )
    if correlated:
        shared_deps.append("correlated_model_family")
    if used_any:
        shared_deps.append("llm_socket_suite")
        partial_err: str | None = None
        if errors:
            shared_deps.append("llm_socket_partial_failure")
            partial_err = _bounded_text("; ".join(errors), 512)
        return "LIVE_MODEL_USED", partial_err, correlated, tuple(sorted(set(shared_deps)))
    detail = "; ".join(errors) if errors else "ENGINE_UNAVAILABLE: no live socket responded"
    return (
        "LIVE_MODEL_UNAVAILABLE",
        _bounded_text(detail, 512),
        True,
        tuple(sorted(set(shared_deps + ["llm_socket_unavailable"]))),
    )


# ------------------------------------------------------------------ organ probes


def _axis_rollup(statuses: list[str]) -> str:
    if not statuses:
        return "ABSTAIN_NO_INPUT"
    if "DETECTED" in statuses:
        return "DETECTED"
    if "DEPENDENCY_UNAVAILABLE" in statuses:
        return "DEPENDENCY_UNAVAILABLE"
    if "LIVE_MODEL_UNAVAILABLE" in statuses:
        return "LIVE_MODEL_UNAVAILABLE"
    if "ABSTAIN_INVALID_INPUT" in statuses:
        return "ABSTAIN_INVALID_INPUT"
    if all(s == "ABSTAIN_NO_INPUT" for s in statuses):
        return "ABSTAIN_NO_INPUT"
    return "CLEAR"


def _probe_world_model_contradictions(
    wm: dict[str, Any], findings: list[CritiqueFinding]
) -> str:
    emitted = False
    for ctr in wm["contradictions"]:
        res_status = ctr.get("resolution_status")
        if type(res_status) is str and res_status in _RESOLVED_CONTRADICTION_STATUSES:
            continue
        sev_raw = ctr.get("severity", "material")
        sev = sev_raw if sev_raw in _SEVERITY_RANK else "material"
        cap = "abstain" if sev == "critical" else "bounded_test"
        keys = ctr.get("fact_keys") or []
        findings.append(_make_finding(
            axis="alternative_explanation",
            organ="world_model.contradictions",
            severity=sev,
            defect_code="OPEN_CONTRADICTION",
            target_keys=[k for k in keys if type(k) is str] + (
                [ctr["contradiction_id"]] if type(ctr.get("contradiction_id")) is str else []
            ),
            evidence={
                "contradiction_id": ctr.get("contradiction_id"),
                "kind": ctr.get("kind"),
                "description": ctr.get("description"),
                "positions": len(ctr.get("positions") or []),
            },
            recommended_cap=cap,
            falsification_test="Supply primary evidence resolving competing positions and record resolution_status.",
        ))
        emitted = True
    for fact in wm["facts"]:
        fk = fact["fact_key"]
        status = _norm_fact_status(fact.get("status"))
        if status == "CONTRADICTED":
            findings.append(_make_finding(
                axis="alternative_explanation",
                organ="world_model.contradictions",
                severity="critical",
                defect_code="CONTRADICTED_FACT",
                target_keys=[fk],
                evidence={"fact_key": fk, "status": status},
                recommended_cap="abstain",
                falsification_test=f"Resolve contradiction on fact {fk} with primary evidence before proceeding.",
            ))
            emitted = True
        elif status == "CONTESTED":
            findings.append(_make_finding(
                axis="alternative_explanation",
                organ="world_model.contradictions",
                severity="material",
                defect_code="CONTESTED_FACT",
                target_keys=[fk],
                evidence={"fact_key": fk, "status": status},
                recommended_cap="bounded_test",
                falsification_test=f"Adjudicate contested fact {fk} with discriminating primary evidence.",
            ))
            emitted = True
    disagreements = wm.get("disagreements_with") or []
    if disagreements:
        findings.append(_make_finding(
            axis="alternative_explanation",
            organ="world_model.contradictions",
            severity="material",
            defect_code="COMPETING_FRAMING_UNRESOLVED",
            target_keys=[d for d in disagreements if type(d) is str],
            evidence={"disagreements_with": disagreements},
            recommended_cap="bounded_test",
            falsification_test="Test discriminating prediction that separates competing world-model framings.",
        ))
        emitted = True
    return "DETECTED" if emitted else "CLEAR"


def _probe_metaconsensus(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("peer_receipts")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, list) or not raw:
        return "ABSTAIN_INVALID_INPUT"
    for item in raw:
        if not isinstance(item, dict) or not _REQUIRED_METACONSENSUS_KEYS <= set(item):
            return "ABSTAIN_INVALID_INPUT"
        if type(item["epistemic_class"]) is not str or not item["epistemic_class"].strip():
            return "ABSTAIN_INVALID_INPUT"
        if type(item["problem_id"]) is not str or not item["problem_id"].strip():
            return "ABSTAIN_INVALID_INPUT"
        if type(item["abstention_state"]) is not str or not item["abstention_state"].strip():
            return "ABSTAIN_INVALID_INPUT"
        if item["abstention_state"] == "NONE" and item.get("output") is None:
            return "ABSTAIN_INVALID_INPUT"
        try:
            digest(item.get("output"))
        except (TypeError, ValueError, OverflowError):
            return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.verification import metaconsensus

    try:
        res = metaconsensus(raw)
    except (KeyError, TypeError, ValueError, OverflowError):
        return "ABSTAIN_INVALID_INPUT"
    state = res.get("state")
    dissent = res.get("dissent") or []
    if state == "CONFLICT":
        findings.append(_make_finding(
            axis="alternative_explanation",
            organ="verification.metaconsensus",
            severity="critical",
            defect_code="METACONSENSUS_CONFLICT",
            target_keys=[str(c.get("problem_id", "")) for c in res.get("conflicting_questions") or []],
            evidence={"conflicting_questions": res.get("conflicting_questions"), "dissent": dissent},
            recommended_cap="handoff",
            falsification_test="Reconcile conflicting outputs within same epistemic class without majority voting.",
        ))
        return "DETECTED"
    if state == "HUMAN_REVIEW_REQUIRED":
        findings.append(_make_finding(
            axis="alternative_explanation",
            organ="verification.metaconsensus",
            severity="material",
            defect_code="HUMAN_REVIEW_REQUIRED",
            target_keys=list((res.get("jurisdictions") or {}).keys()),
            evidence={"state": state, "dissent": dissent},
            recommended_cap="handoff",
            falsification_test="Obtain authorized human review for normative/legal/institutional jurisdiction.",
        ))
        return "DETECTED"
    if state == "ABSTAIN":
        findings.append(_make_finding(
            axis="alternative_explanation",
            organ="verification.metaconsensus",
            severity="material",
            defect_code="METACONSENSUS_ABSTAIN",
            target_keys=[],
            evidence={"state": state, "dissent": dissent},
            recommended_cap="abstain",
            falsification_test="Supply non-abstaining verified receipts covering the missing evidence.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_statistical(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("statistical_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping):
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.patterns import detect_statistical_motifs

    try:
        res = detect_statistical_motifs(raw)
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    motifs = res.get("motifs") or {}
    if not motifs:
        return "ABSTAIN_NO_INPUT"
    emitted = False
    has_abstain = False
    for name in ("robust_anomalies", "regime_shifts"):
        info = motifs.get(name)
        if not isinstance(info, Mapping):
            continue
        if info.get("status") == "ABSTAIN":
            has_abstain = True
        elif info.get("present") is True:
            findings.append(_make_finding(
                axis="alternative_explanation",
                organ="patterns.statistical",
                severity="material",
                defect_code="STATISTICAL_ANOMALY" if name == "robust_anomalies" else "REGIME_SHIFT_DETECTED",
                target_keys=[name],
                evidence=info,
                recommended_cap="bounded_test",
                falsification_test="Verify whether anomaly/shift reflects a distinct underlying regime.",
            ))
            emitted = True
    if emitted:
        return "DETECTED"
    if has_abstain:
        return "ABSTAIN_INVALID_INPUT"
    return "CLEAR"


def _probe_alchemy(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    sig = specs.get("alchemy_signature")
    if sig is None:
        return "ABSTAIN_NO_INPUT"
    from greg.cognition.patterns import match_alchemy_isomorphisms

    kwargs: dict[str, Any] = {}
    if specs.get("alchemy_catalog_path") is not None:
        raw_path = specs["alchemy_catalog_path"]
        if not isinstance(raw_path, (str, PathLike)):
            return "ABSTAIN_INVALID_INPUT"
        try:
            raw_str = str(raw_path)
            if "\x00" in raw_str:
                return "ABSTAIN_INVALID_INPUT"
            path_obj = Path(raw_path)
        except (TypeError, ValueError):
            return "ABSTAIN_INVALID_INPUT"
        if path_obj.suffix.lower() != ".json":
            return "ABSTAIN_INVALID_INPUT"
        try:
            abs_path = path_obj if path_obj.is_absolute() else (Path.cwd() / path_obj)
            if any(p.is_symlink() for p in (abs_path, *abs_path.parents)):
                return "ABSTAIN_INVALID_INPUT"
            allowed_root = _ALLOWED_ALCHEMY_ROOT.resolve(strict=True)
            resolved = abs_path.resolve(strict=True)
            if not resolved.is_relative_to(allowed_root) or not resolved.is_file():
                return "ABSTAIN_INVALID_INPUT"
            raw_cat = json.loads(resolved.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, TypeError):
            return "ABSTAIN_INVALID_INPUT"
        if not isinstance(raw_cat, dict):
            return "ABSTAIN_INVALID_INPUT"
        entries = raw_cat.get("entries")
        if entries is not None and (not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries)):
            return "ABSTAIN_INVALID_INPUT"
        kwargs["catalog_path"] = resolved
    try:
        res = match_alchemy_isomorphisms(sig, **kwargs)
    except (OSError, UnicodeDecodeError, ValueError, TypeError, AttributeError, OverflowError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    if res.get("status") == "ABSTAIN":
        return "ABSTAIN_INVALID_INPUT"
    warnings = res.get("negative_evidence_warnings") or []
    for warn in warnings:
        findings.append(_make_finding(
            axis="alternative_explanation",
            organ="patterns.alchemy",
            severity="material",
            defect_code="HISTORICAL_NEGATIVE_EVIDENCE",
            target_keys=[str(warn.get("id", ""))],
            evidence=warn,
            recommended_cap="bounded_test",
            falsification_test="Demonstrate root cause of the recorded NEGATIVE_EVIDENCE failure is eliminated.",
        ))
    return "DETECTED" if warnings else "CLEAR"


def _probe_institutional(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("institutional_records")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping):
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.patterns import detect_institutional_motifs

    res = detect_institutional_motifs(raw)
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    motifs = res.get("motifs") or {}
    emitted = False
    invalid_seen = False
    evaluated_seen = False
    for name, info in sorted(motifs.items()):
        if not isinstance(info, Mapping):
            continue
        st = info.get("status")
        if st == "DETECTED" and info.get("present") is True:
            evaluated_seen = True
            crit = name in ("proof_failure", "settlement_failure", "gatekeeper_capture", "eligibility_failure")
            findings.append(_make_finding(
                axis="incentive_failure",
                organ="patterns.institutional",
                severity="critical" if crit else "material",
                defect_code=name.upper(),
                target_keys=[name],
                evidence=info.get("evidence"),
                recommended_cap="abstain" if name in ("proof_failure", "settlement_failure") else "bounded_test",
                falsification_test=f"Provide structural evidence eliminating {name} incentive misalignment.",
            ))
            emitted = True
        elif st == "NOT_DETECTED":
            evaluated_seen = True
        elif info.get("evidence") == "invalid field types":
            invalid_seen = True
    if emitted:
        return "DETECTED"
    if invalid_seen:
        return "ABSTAIN_INVALID_INPUT"
    if evaluated_seen:
        return "CLEAR"
    return "ABSTAIN_NO_INPUT"


def _probe_collusion(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("collusion_audit")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping):
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.epistemic_tom import (
        EpistemicStoreError,
        collusion_audit_from_counts,
        similarity_gap_audit,
    )

    try:
        thr = raw.get("threshold", DEFAULT_COLLUSION_THRESHOLD)
        if all(k in raw for k in ("self_c_peer_c", "self_c_peer_d", "self_d_peer_c", "self_d_peer_d")):
            res = collusion_audit_from_counts(
                self_c_peer_c=raw["self_c_peer_c"],
                self_c_peer_d=raw["self_c_peer_d"],
                self_d_peer_c=raw["self_d_peer_c"],
                self_d_peer_d=raw["self_d_peer_d"],
                prior_alpha=raw.get("prior_alpha", 1.0),
                prior_beta=raw.get("prior_beta", 1.0),
                threshold=thr,
            )
        elif "p_peer_c_given_self_c" in raw and "p_peer_c_given_self_d" in raw:
            res = similarity_gap_audit(
                raw["p_peer_c_given_self_c"],
                raw["p_peer_c_given_self_d"],
                threshold=thr,
            )
        else:
            return "ABSTAIN_INVALID_INPUT"
    except (EpistemicStoreError, OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if res.get("collusion_review_required") is True:
        findings.append(_make_finding(
            axis="incentive_failure",
            organ="epistemic_tom.similarity_gap_audit",
            severity="material",
            defect_code="COLLUSION_REVIEW_REQUIRED",
            target_keys=["delta_p"],
            evidence=res,
            recommended_cap="bounded_test",
            falsification_test="Confirm peer responses are independent across distinct incentive domains.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_leverage(
    specs: Mapping[str, Any],
    *,
    debate_id: str,
    round_id: str,
    private_secrets: tuple[str, ...],
    findings: list[CritiqueFinding],
) -> str:
    prob = specs.get("leverage_problem")
    if prob is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(prob, Mapping):
        return "ABSTAIN_INVALID_INPUT"
    from foundry.lawful_leverage import LeverageRefused, compile_for_mission

    mission_id = specs.get("leverage_mission_id") or f"debate:{debate_id}:{round_id}"
    try:
        res = compile_for_mission(
            dict(prob),
            mission_id=str(mission_id),
            consequences_by_candidate=specs.get("consequences_by_candidate"),
            default_consequences=specs.get("default_consequences"),
            collateral_ceilings=specs.get("collateral_ceilings"),
            private_secrets=private_secrets,
        )
    except LeverageRefused:
        return "ABSTAIN_INVALID_INPUT"
    emitted = False
    breaches = res.get("collateral_breaches") or {}
    if breaches:
        findings.append(_make_finding(
            axis="incentive_failure",
            organ="foundry.lawful_leverage",
            severity="critical",
            defect_code="COLLATERAL_BREACH",
            target_keys=sorted(breaches.keys()),
            evidence={"collateral_breaches": breaches},
            recommended_cap="handoff",
            falsification_test="Lower collateral exposure below ceiling on all breached dimensions.",
        ))
        emitted = True
    selected_cv = res.get("selected_collateral_vector") or {}
    unmeasured = selected_cv.get("unmeasured") or []
    if unmeasured:
        findings.append(_make_finding(
            axis="incentive_failure",
            organ="foundry.lawful_leverage",
            severity="material",
            defect_code="UNMEASURED_COLLATERAL",
            target_keys=[str(d) for d in unmeasured],
            evidence={"selected": res.get("selected"), "unmeasured": unmeasured},
            recommended_cap="bounded_test",
            falsification_test="Measure missing collateral dimensions (currently defaulted to worst-case 1.0).",
        ))
        emitted = True
    report = res.get("report") or {}
    if report.get("selection_basis") == "PRIOR_ONLY":
        findings.append(_make_finding(
            axis="incentive_failure",
            organ="foundry.lawful_leverage",
            severity="material",
            defect_code="PRIOR_ONLY_LEVERAGE",
            target_keys=[str(res.get("selected", ""))],
            evidence={"selection_basis": "PRIOR_ONLY"},
            recommended_cap="bounded_test",
            falsification_test="Gather empirical pilot evidence replacing prior-only leverage ranking.",
        ))
        emitted = True
    tradeoffs = report.get("value_tradeoffs_for_founder") or []
    if tradeoffs:
        findings.append(_make_finding(
            axis="incentive_failure",
            organ="foundry.lawful_leverage",
            severity="material",
            defect_code="FOUNDER_TRADEOFF_REQUIRED",
            target_keys=[str(res.get("selected", ""))],
            evidence={"value_tradeoffs_for_founder": tradeoffs},
            recommended_cap="handoff",
            falsification_test="Obtain explicit founder adjudication of irreducible value tradeoffs.",
        ))
        emitted = True
    return "DETECTED" if emitted else "CLEAR"


def _text_mentions_synthetic(value: str) -> bool:
    folded_up = _fold_token(value).upper()
    if "SYNTHETIC" in folded_up:
        return True
    return "SYNTHETIC" in _NON_ALNUM_UPPER_RE.sub("", folded_up)


def _fact_has_synthetic_provenance(fact: Mapping[str, Any]) -> bool:
    provs = fact.get("provenance")
    if provs is None:
        return False
    if isinstance(provs, Mapping):
        provs_iter: list[Any] = [provs]
    elif isinstance(provs, (list, tuple)):
        provs_iter = list(provs)
    elif isinstance(provs, str):
        return (not _fold_token(provs)) or _text_mentions_synthetic(provs)
    else:
        return True
    for prov in provs_iter:
        if isinstance(prov, str):
            if (not _fold_token(prov)) or _text_mentions_synthetic(prov):
                return True
            continue
        if not isinstance(prov, Mapping):
            return True
        sq = prov.get("source_quality")
        if sq is not None:
            if type(sq) is not str:
                return True
            if (not _fold_token(sq)) or _text_mentions_synthetic(sq):
                return True
        if prov.get("synthetic") is not None and prov.get("synthetic") is not False:
            return True
        src_ref = prov.get("source_ref")
        if src_ref is not None:
            if type(src_ref) is not str:
                return True
            if (not _fold_token(src_ref)) or _text_mentions_synthetic(src_ref):
                return True
            try:
                from greg.cognition.world_model import _is_synthetic_source_ref

                if _is_synthetic_source_ref(src_ref):
                    return True
            except ImportError:
                pass
    return False


def _probe_world_model_missing_constraints(
    wm: dict[str, Any], findings: list[CritiqueFinding]
) -> str:
    emitted = False
    missing_fact_emitted = False
    for fact in wm["facts"]:
        fk = fact["fact_key"]
        raw_status = fact.get("status")
        status = _norm_fact_status(raw_status)
        raw_validity = fact.get("validity")
        validity = _fold_token(raw_validity).upper() if type(raw_validity) is str else ""
        bad_validity = raw_validity is not None and validity not in _ALLOWED_FACT_VALIDITIES
        no_payload = fact.get("value") is None and fact.get("uncertainty_interval") is None
        if (
            status in ("MISSING_DATA", "UNRESOLVED_ABSTAIN")
            or validity == "INVALIDATED"
            or bad_validity
            or no_payload
            or (raw_status is not None and status not in _ALLOWED_FACT_STATUSES)
        ):
            req = validity == "INVALIDATED" or bad_validity or (fact.get("required") is not False)
            findings.append(_make_finding(
                axis="missing_constraint",
                organ="world_model.audit",
                severity="critical" if req else "minor",
                defect_code="MISSING_DATA",
                target_keys=[fk],
                evidence={"fact_key": fk, "status": status, "validity": validity, "required": req},
                recommended_cap="abstain" if req else "bounded_test",
                falsification_test=f"Supply verified value or uncertainty interval with provenance for {fk}.",
            ))
            emitted = True
            missing_fact_emitted = True

    if wm.get("has_unresolved_missing") is True and not missing_fact_emitted:
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="world_model.audit",
            severity="critical",
            defect_code="MISSING_DATA",
            target_keys=[wm["world_model_id"]],
            evidence={"has_unresolved_missing": True},
            recommended_cap="abstain",
            falsification_test="Resolve missing required world-model inputs before proceeding.",
        ))
        emitted = True

    unit_hit = False
    for cf in wm["consistency_findings"]:
        if type(cf) is str and cf.startswith(("UNIT_MISMATCH", "FORMULA_INVALID", "UNIT_INVALID_UNARY")):
            unit_hit = True
            findings.append(_make_finding(
                axis="missing_constraint",
                organ="world_model.audit",
                severity="critical",
                defect_code="UNIT_MISMATCH",
                target_keys=[cf.split(":")[1]] if ":" in cf else [],
                evidence=cf,
                recommended_cap="abstain",
                falsification_test="Fix dimensional units or formula_term so symbolic_law.term_unit matches.",
            ))
            emitted = True

    if wm.get("internal_consistency") is False and not unit_hit:
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="world_model.audit",
            severity="critical",
            defect_code="INTERNAL_INCONSISTENCY",
            target_keys=wm["consistency_findings"][:8],
            evidence={"consistency_findings": wm["consistency_findings"]},
            recommended_cap="abstain",
            falsification_test="Resolve internal consistency findings without fabricating measurements.",
        ))
        emitted = True

    if wm.get("evidence_grounded") is False:
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="world_model.audit",
            severity="material",
            defect_code="UNGROUNDED_MODEL",
            target_keys=[wm["world_model_id"]],
            evidence={"evidence_grounded": False},
            recommended_cap="bounded_test",
            falsification_test="Attach primary or verified evidence citations covering all modeled facts.",
        ))
        emitted = True

    synthetic_facts = [f["fact_key"] for f in wm["facts"] if _fact_has_synthetic_provenance(f)]
    if wm.get("has_synthetic_provenance") is True or synthetic_facts:
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="world_model.audit",
            severity="material",
            defect_code="UNVERIFIED_SYNTHETIC_CLAIM",
            target_keys=[wm["world_model_id"], *synthetic_facts],
            evidence={
                "has_synthetic_provenance": wm.get("has_synthetic_provenance") is True,
                "synthetic_fact_keys": synthetic_facts,
            },
            recommended_cap="bounded_test",
            falsification_test="Replace synthetic case-study provenance with primary empirical data.",
        ))
        emitted = True

    if not wm.get("externally_verified", False):
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="world_model.audit",
            severity="minor",
            defect_code="NOT_EXTERNALLY_VERIFIED",
            target_keys=[wm["world_model_id"]],
            evidence={"externally_verified": False},
            recommended_cap="bounded_test",
            falsification_test="Obtain external primary verification before recommending full commitment.",
        ))
        emitted = True

    return "DETECTED" if emitted else "CLEAR"


def _probe_prompt_injection(
    breaker_ctx: Mapping[str, Any], findings: list[CritiqueFinding]
) -> str:
    from greg.cognition.verification import scan_prompt_injection_data

    hits = scan_prompt_injection_data(dict(breaker_ctx))
    if hits:
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="verification.prompt_injection",
            severity="critical",
            defect_code="PROMPT_INJECTION_IN_SOURCE",
            target_keys=["source_data"],
            evidence={"hit_count": len(hits), "hits": hits[:5]},
            recommended_cap="abstain",
            falsification_test="Remove untrusted instruction-like spans from source input and re-scan.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_graph_motifs(
    wm: dict[str, Any],
    specs: Mapping[str, Any],
    findings: list[CritiqueFinding],
) -> tuple[str, str]:
    """Return ``(missing_constraint_status, cascading_consequence_status)``."""
    gspec = specs.get("graph_spec")
    if gspec is None:
        if not wm["causal_edges"]:
            return "ABSTAIN_NO_INPUT", "ABSTAIN_NO_INPUT"
        gspec = {
            "nodes": sorted(wm["facts_by_key"].keys()),
            "edges": [
                {
                    "id": f"wm_e{idx}",
                    "source": e["source"],
                    "target": e["target"],
                    "kind": str(e.get("kind") or e.get("mechanism") or "dependency"),
                    "verified": e.get("verified") is True,
                    "requires_verification": _requires_verification_flag(e.get("requires_verification")),
                }
                for idx, e in enumerate(wm["causal_edges"])
            ],
        }
    elif not isinstance(gspec, Mapping):
        return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
    else:
        raw_nodes = gspec.get("nodes")
        if raw_nodes is not None and (
            isinstance(raw_nodes, (str, bytes, bytearray, Mapping))
            or not isinstance(raw_nodes, Iterable)
        ):
            return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
        for thr_key in ("hhi_threshold", "cascade_threshold"):
            if thr_key in gspec and gspec[thr_key] is not None:
                try:
                    _require_finite_float(gspec[thr_key], f"graph_spec.{thr_key}")
                except AdversarialDebateError:
                    return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
        for kinds_key in ("action_edge_kinds", "verification_edge_kinds"):
            if kinds_key in gspec and gspec[kinds_key] is not None:
                kv = gspec[kinds_key]
                if isinstance(kv, (str, bytes, bytearray, Mapping)) or not isinstance(kv, Iterable):
                    return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
        raw_edges = gspec.get("edges")
        if not isinstance(raw_edges, list):
            return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
        norm_edges: list[Any] = []
        for edge in raw_edges:
            if isinstance(edge, Mapping):
                if "source" not in edge or "target" not in edge or edge["source"] is None or edge["target"] is None:
                    return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
                ed = dict(edge)
                if "verified" in ed:
                    ed["verified"] = ed["verified"] is True
                if "requires_verification" in ed:
                    ed["requires_verification"] = _requires_verification_flag(ed["requires_verification"])
                norm_edges.append(ed)
            elif isinstance(edge, (list, tuple)) and len(edge) >= 2:
                norm_edges.append(edge)
            else:
                return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
        gspec = {**dict(gspec), "edges": norm_edges}

    from greg.cognition.patterns import detect_graph_motifs

    try:
        res = detect_graph_motifs(gspec)
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE", "DEPENDENCY_UNAVAILABLE"
    if res.get("status") != "EVALUATED":
        return "ABSTAIN_INVALID_INPUT", "ABSTAIN_INVALID_INPUT"

    motifs = res.get("motifs") or {}
    mc_hit = False
    cc_hit = False

    mve = motifs.get("missing_verification_edge")
    if isinstance(mve, Mapping) and mve.get("present") is True:
        ev = mve.get("evidence") or []
        high_risk = any(str(e.get("kind", "")).lower() in _HIGH_RISK_EDGE_KINDS for e in ev if isinstance(e, Mapping))
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="patterns.graph",
            severity="critical" if high_risk else "material",
            defect_code="MISSING_VERIFICATION_EDGE",
            target_keys=[str(e.get("target", "")) for e in ev if isinstance(e, Mapping)],
            evidence=mve,
            recommended_cap="handoff" if high_risk else "bounded_test",
            falsification_test="Insert an explicit independent verification edge covering each flagged action.",
        ))
        mc_hit = True

    for name in (
        "single_chokepoint",
        "dependency_concentration",
        "hub_spoke_fragility",
        "circular_dependency",
        "bottleneck_cascade",
        "fragile_bridge",
    ):
        info = motifs.get(name)
        if isinstance(info, Mapping) and info.get("present") is True:
            is_cycle = name == "circular_dependency"
            findings.append(_make_finding(
                axis="cascading_consequence",
                organ="patterns.graph",
                severity="critical" if is_cycle else "material",
                defect_code=name.upper(),
                target_keys=[name],
                evidence=info,
                recommended_cap="abstain" if is_cycle else "bounded_test",
                falsification_test=f"Add redundancy or break cycle eliminating {name}.",
            ))
            cc_hit = True

    return ("DETECTED" if mc_hit else "CLEAR"), ("DETECTED" if cc_hit else "CLEAR")


def _probe_temporal(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("temporal_model")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping):
        return "ABSTAIN_INVALID_INPUT"
    for req in ("states", "initial", "transitions", "labels"):
        if req not in raw:
            return "ABSTAIN_INVALID_INPUT"
    max_states = raw.get("max_states", 10_000)
    max_depth = raw.get("max_depth", 64)
    if type(max_states) is not int or max_states <= 0 or type(max_depth) is not int or max_depth <= 0:
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.temporal_check import check_temporal_model

    try:
        res = check_temporal_model(
            raw["states"],
            raw["initial"],
            raw["transitions"],
            raw["labels"],
            property_kind=raw.get("property_kind", "auto"),
            formula=raw.get("formula"),
            max_states=max_states,
            max_depth=max_depth,
        )
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    if out.get("verdict") == "VIOLATED":
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="temporal_check",
            severity="critical",
            defect_code="TEMPORAL_VIOLATION",
            target_keys=list(out.get("trace_stem") or ()),
            evidence={
                "verdict": out.get("verdict"),
                "trace_stem": out.get("trace_stem"),
                "trace_cycle": out.get("trace_cycle"),
                "deadlock_states": (res.get("certificate") or {}).get("deadlock_states"),
            },
            recommended_cap="abstain",
            falsification_test="Modify workflow transitions so temporal property holds with zero counterexample.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_verify_unified(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("verification_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping):
        return "ABSTAIN_INVALID_INPUT"

    needs_z3 = raw.get("problem") is not None or (
        isinstance(raw.get("native_args"), Mapping)
        and raw["native_args"].get("family") in ("formal", "optimization")
    )
    z3_missing = False
    if needs_z3:
        try:
            import z3  # noqa: F401
        except ImportError:
            z3_missing = True

    try:
        from greg.cognition.verification import verify_unified

        report = verify_unified(**dict(raw))
    except ImportError:
        return "DEPENDENCY_UNAVAILABLE"
    except (CognitionError, KeyError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"

    vfindings = report.get("findings") or []
    native_res = report.get("native_result") or {}
    cross = native_res.get("cross_check") if isinstance(native_res, Mapping) else None
    dissent = report.get("dissent") or []
    if not z3_missing and needs_z3:
        if (isinstance(cross, Mapping) and cross.get("status") == "NOT_RUN") or any(
            isinstance(d, str) and (
                "z3-solver is not installed" in d
                or "engine unavailable" in d
                or "premises contradict each other was not established" in d
            )
            for d in dissent
        ):
            z3_missing = True

    emitted = False
    for vf in vfindings:
        if not isinstance(vf, Mapping):
            continue
        kind = str(vf.get("kind") or "verifier_finding")
        sev_raw = str(vf.get("severity") or "material")
        sev = "critical" if sev_raw == "critical" else ("minor" if sev_raw == "minor" else "material")
        if kind == "vacuous_premises_unestablished" and z3_missing:
            continue
        findings.append(_make_finding(
            axis="missing_constraint",
            organ="verification.verify_unified",
            severity=sev,
            defect_code=kind.upper(),
            target_keys=[str(vf["target"])] if vf.get("target") is not None else [],
            evidence=vf,
            recommended_cap="abstain" if sev == "critical" else "bounded_test",
            falsification_test="Resolve unified verifier finding and obtain independent re-verification.",
        ))
        emitted = True
    if z3_missing:
        return "DEPENDENCY_UNAVAILABLE"
    return "DETECTED" if emitted else "CLEAR"


def _probe_cvar(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("cvar_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping) or "returns_matrix" not in raw:
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.ergodic_submodular import cvar_lp_optimize

    try:
        res = cvar_lp_optimize(
            raw["returns_matrix"],
            alpha=raw.get("alpha", 0.95),
            min_expected_return=raw.get("min_expected_return"),
        )
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    max_cvar = raw.get("max_allowed_cvar")
    if max_cvar is not None:
        try:
            max_cvar_f = _require_finite_float(max_cvar, "cvar_spec.max_allowed_cvar")
        except AdversarialDebateError:
            return "ABSTAIN_INVALID_INPUT"
        if max_cvar_f is not None and float(out["cvar"]) > max_cvar_f:
            findings.append(_make_finding(
                axis="missing_constraint",
                organ="ergodic_submodular.cvar_lp",
                severity="material",
                defect_code="CVAR_TAIL_BREACH",
                target_keys=["cvar"],
                evidence={"cvar": out["cvar"], "max_allowed_cvar": max_cvar_f, "var_zeta": out.get("var_zeta")},
                recommended_cap="bounded_test",
                falsification_test="Reallocate weights or hedge tail scenarios so LP CVaR <= max_allowed_cvar.",
            ))
            return "DETECTED"
    return "CLEAR"


def _probe_blast_radius(wm: dict[str, Any], findings: list[CritiqueFinding]) -> str:
    if not wm["causal_edges"]:
        return "CLEAR"
    emitted = False
    for fact in wm["facts"]:
        fk = fact["fact_key"]
        status = _norm_fact_status(fact.get("status"))
        raw_validity = fact.get("validity")
        validity = _fold_token(raw_validity).upper() if type(raw_validity) is str else ""
        bad_validity = raw_validity is not None and validity not in _ALLOWED_FACT_VALIDITIES
        if (
            status in ("MISSING_DATA", "UNRESOLVED_ABSTAIN", "CONTRADICTED", "CONTESTED")
            or validity == "INVALIDATED"
            or bad_validity
        ):
            blast = _downstream_bfs(wm["causal_edges"], fk)
            if blast:
                is_hard = validity == "INVALIDATED" or bad_validity or status == "CONTRADICTED" or len(blast) >= 2
                findings.append(_make_finding(
                    axis="cascading_consequence",
                    organ="world_model.blast_radius",
                    severity="critical" if is_hard else "material",
                    defect_code="INVALIDATED_CASCADE",
                    target_keys=[fk] + list(blast),
                    evidence={"root": fk, "status": status, "validity": validity, "downstream": list(blast)},
                    recommended_cap="abstain" if (validity == "INVALIDATED" or bad_validity) else "bounded_test",
                    falsification_test=f"Resolve root node {fk} and re-verify all {len(blast)} downstream nodes.",
                ))
                emitted = True
    return "DETECTED" if emitted else "CLEAR"


def _probe_queueing(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("queueing_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping) or not all(k in raw for k in ("arrival_rate", "service_rate", "servers")):
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.dynamical_queueing import queueing_cliff

    try:
        res = queueing_cliff(
            raw["arrival_rate"],
            raw["service_rate"],
            raw["servers"],
            ca=raw.get("ca", 1.0),
            cs=raw.get("cs", 1.0),
        )
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    stab = out.get("stability")
    if stab == "UNSTABLE_OVERLOADED":
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="dynamical_queueing.queueing_cliff",
            severity="critical",
            defect_code="QUEUEING_OVERLOAD",
            target_keys=["rho"],
            evidence=out,
            recommended_cap="abstain",
            falsification_test="Add servers or lower arrival_rate so utilization rho < 0.85.",
        ))
        return "DETECTED"
    if stab == "WARNING_CLIFF":
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="dynamical_queueing.queueing_cliff",
            severity="material",
            defect_code="QUEUEING_CLIFF",
            target_keys=["rho"],
            evidence=out,
            recommended_cap="bounded_test",
            falsification_test="Provision headroom reducing utilization rho below the 0.85 cliff threshold.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_stability(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("stability_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping) or "A" not in raw:
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.dynamical_queueing import check_stability

    try:
        res = check_stability(raw["A"], system_mode=raw.get("system_mode", "continuous"))
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    verdict = out.get("stability")
    if verdict == "UNSTABLE":
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="dynamical_queueing.check_stability",
            severity="critical",
            defect_code="UNSTABLE_JACOBIAN",
            target_keys=["jacobian"],
            evidence=out,
            recommended_cap="abstain",
            falsification_test="Redesign feedback gains until eigenvalues certify Lyapunov stability.",
        ))
        return "DETECTED"
    if verdict == "MARGINAL":
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="dynamical_queueing.check_stability",
            severity="material",
            defect_code="MARGINAL_STABILITY",
            target_keys=["jacobian"],
            evidence=out,
            recommended_cap="bounded_test",
            falsification_test="Add damping margin so Lyapunov SPD residual certifies asymptotic stability.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_sde(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("sde_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping):
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.dynamical_queueing import simulate_jump_diffusion

    raw_seed = raw.get("seed", 0)
    if type(raw_seed) is not int or raw_seed < 0:
        return "ABSTAIN_INVALID_INPUT"
    try:
        res = simulate_jump_diffusion(dict(raw), seed=raw_seed)
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    try:
        thr = _require_finite_float(raw.get("max_tail_prob", 0.05), "sde_spec.max_tail_prob", min_value=0.0)
    except AdversarialDebateError:
        return "ABSTAIN_INVALID_INPUT"
    if thr is not None and float(out["tail_prob"]) > thr:
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="dynamical_queueing.simulate_jump_diffusion",
            severity="material",
            defect_code="FAT_TAIL_EXCURSION",
            target_keys=["tail_prob"],
            evidence={"tail_prob": out["tail_prob"], "max_tail_prob": thr, "p99": out.get("p99"), "seed": out.get("seed")},
            recommended_cap="bounded_test",
            falsification_test="Add shock absorber or buffer lowering seeded jump-diffusion tail_prob <= threshold.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_kelly(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("kelly_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping) or "outcomes" not in raw or "probs" not in raw:
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.ergodic_submodular import ergodic_kelly_size

    try:
        res = ergodic_kelly_size(
            raw["outcomes"],
            raw["probs"],
            fraction=raw.get("fraction", 0.5),
            max_leverage=raw.get("max_leverage", 1.0),
            ruin_floor=raw.get("ruin_floor", -0.999),
        )
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if _is_dep_unavailable(res):
        return "DEPENDENCY_UNAVAILABLE"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    if out.get("reject_ruin") is True:
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="ergodic_submodular.ergodic_kelly",
            severity="critical",
            defect_code="RUIN_RISK",
            target_keys=["ruin_floor"],
            evidence=out,
            recommended_cap="abstain",
            falsification_test="Eliminate absorbing-barrier loss states (outcome <= -1.0) before sizing exposure.",
        ))
        return "DETECTED"
    return "CLEAR"


def _probe_submodular(specs: Mapping[str, Any], findings: list[CritiqueFinding]) -> str:
    raw = specs.get("submodular_spec")
    if raw is None:
        return "ABSTAIN_NO_INPUT"
    if not isinstance(raw, Mapping) or "universe_sets" not in raw or "budget_k" not in raw:
        return "ABSTAIN_INVALID_INPUT"
    from greg.cognition.ergodic_submodular import submodular_lazy_greedy

    try:
        res = submodular_lazy_greedy(
            raw["universe_sets"],
            raw["budget_k"],
            weights=raw.get("weights"),
        )
    except (OverflowError, TypeError, ValueError):
        return "ABSTAIN_INVALID_INPUT"
    if res.get("status") != "ANSWER":
        return "ABSTAIN_INVALID_INPUT"
    out = res.get("output") or {}
    cert = res.get("certificate") or {}
    total_w = float(cert.get("total_weight", 0.0))
    cov_w = float(out.get("coverage_value", 0.0))
    if total_w > 0.0 and cov_w + 1e-9 < total_w:
        uncovered_frac = max(0.0, (total_w - cov_w) / total_w)
        findings.append(_make_finding(
            axis="cascading_consequence",
            organ="ergodic_submodular.submodular_greedy",
            severity="material" if uncovered_frac > 0.25 else "minor",
            defect_code="UNCOVERED_RISK_EXPOSURE",
            target_keys=["coverage_value"],
            evidence={
                "selected": out.get("selected"),
                "coverage_value": cov_w,
                "total_weight": total_w,
                "uncovered_fraction": round(uncovered_frac, 6),
                "certified_ratio": out.get("certified_ratio"),
            },
            recommended_cap="bounded_test",
            falsification_test="Increase coverage budget_k or add sets covering residual high-weight risks.",
        ))
        return "DETECTED"
    return "CLEAR"


# ------------------------------------------------------------------ public API


def _preguard_world_model_and_specs(
    world_model: Any,
    organ_specs: Mapping[str, Any] | None,
    secrets: tuple[str, ...],
    *,
    context: str,
) -> Any:
    """Convert non-Mapping world_model once via .to_dict() and guard raw inputs before normalization."""
    raw_wm: Any = world_model
    invalid_to_dict = False
    if not isinstance(world_model, Mapping) and world_model is not None:
        to_dict = getattr(world_model, "to_dict", None)
        if callable(to_dict):
            raw_wm = to_dict()
            invalid_to_dict = not isinstance(raw_wm, Mapping)
    raw_guard: dict[str, Any] = {"world_model": raw_wm}
    if organ_specs is not None:
        raw_guard["organ_specs"] = organ_specs
    _guard_private_secrets(raw_guard, secrets, context=context)
    if invalid_to_dict:
        raise AdversarialDebateError("world_model.to_dict() must return a Mapping")
    return raw_wm


def run_breaker_critique(
    world_model: Any,
    *,
    debate_id: str,
    round_id: str,
    breaker_id: str = "breaker.deterministic",
    breaker_model_family: str = "",
    builder_model_family: str | None = None,
    organ_specs: Mapping[str, Any] | None = None,
    require_live_llm: bool = False,
    llm_sockets: Mapping[str, Any] | None = None,
    allow_deterministic_fallback: bool = True,
    budget_seconds: float = 5.0,
    private_secrets: Iterable[str] = (),
) -> BreakerReport:
    """Execute isolated, strictly non-mutating Breaker critique across all 4 attack axes."""
    started = time.monotonic()
    _require_id(debate_id, "debate_id")
    _require_id(round_id, "round_id")
    _require_id(breaker_id, "breaker_id")
    if type(breaker_model_family) is not str or len(breaker_model_family) > MAX_ID_CHARS:
        raise AdversarialDebateError("invalid breaker_model_family")
    if builder_model_family is not None and (
        type(builder_model_family) is not str or len(builder_model_family) > MAX_ID_CHARS
    ):
        raise AdversarialDebateError("invalid builder_model_family")
    _require_bool(require_live_llm, "require_live_llm")
    _require_bool(allow_deterministic_fallback, "allow_deterministic_fallback")
    _require_finite_float(budget_seconds, "budget_seconds", min_value=1e-6)
    secrets = _materialize_secrets(private_secrets)

    _guard_private_secrets(
        {
            "debate_id": debate_id,
            "round_id": round_id,
            "breaker_id": breaker_id,
            "breaker_model_family": breaker_model_family,
            "builder_model_family": builder_model_family,
        },
        secrets,
        context="adversarial_debate.ids",
    )
    _guard_model_family(
        breaker_model_family, secrets, context="adversarial_debate.breaker_family"
    )
    _guard_model_family(
        builder_model_family, secrets, context="adversarial_debate.builder_family"
    )

    wm_input = _preguard_world_model_and_specs(
        world_model,
        organ_specs,
        secrets,
        context="adversarial_debate.raw_context",
    )
    ctx = build_breaker_context(wm_input, organ_specs=organ_specs)
    _guard_private_secrets(ctx, secrets, context="adversarial_debate.context")
    wm = ctx["world_model"]
    specs = ctx["organ_specs"]

    llm_status, llm_err, correlated, shared_deps = _probe_llm_sockets(
        require_live_llm=require_live_llm,
        llm_sockets=llm_sockets,
        breaker_ctx=ctx,
        breaker_model_family=breaker_model_family,
        builder_model_family=builder_model_family,
    )

    if llm_status == "LIVE_MODEL_UNAVAILABLE" and not allow_deterministic_fallback:
        elapsed = max(0.0, time.monotonic() - started)
        early_report = BreakerReport(
            debate_id=debate_id,
            round_id=round_id,
            breaker_id=breaker_id,
            breaker_model_family=_normalize_family(breaker_model_family),
            world_model_id=wm["world_model_id"],
            version_id=wm["version_id"],
            world_model_digest=wm["version_digest"],
            axis_statuses=tuple((ax, "LIVE_MODEL_UNAVAILABLE") for ax in ATTACK_AXES),
            organ_statuses=(("llm_debate", "LIVE_MODEL_UNAVAILABLE"),),
            findings=(),
            recommended_disposition_cap="abstain",
            can_rewrite_builder_verdict=False,
            correlated_model_family=True,
            shared_dependencies=shared_deps,
            llm_debate_status=llm_status,
            llm_debate_error=llm_err,
            compute_seconds=round(elapsed, 6),
            argument_count=0,
            authority_created=False,
        )
        _guard_private_secrets(
            early_report.to_dict(), secrets, context="adversarial_debate"
        )
        return early_report

    findings: list[CritiqueFinding] = []
    organ_statuses: dict[str, str] = {}
    axis_probes: dict[str, list[str]] = {ax: [] for ax in ATTACK_AXES}

    def _record(axis: str, organ: str, status: str) -> None:
        organ_statuses[organ] = status
        axis_probes[axis].append(status)

    # Axis 1: alternative_explanation
    _record("alternative_explanation", "world_model.contradictions", _probe_world_model_contradictions(wm, findings))
    _record("alternative_explanation", "verification.metaconsensus", _probe_metaconsensus(specs, findings))
    _record("alternative_explanation", "patterns.statistical", _probe_statistical(specs, findings))
    _record("alternative_explanation", "patterns.alchemy", _probe_alchemy(specs, findings))

    # Axis 2: incentive_failure
    _record("incentive_failure", "patterns.institutional", _probe_institutional(specs, findings))
    _record("incentive_failure", "epistemic_tom.similarity_gap_audit", _probe_collusion(specs, findings))
    _record(
        "incentive_failure",
        "foundry.lawful_leverage",
        _probe_leverage(
            specs,
            debate_id=debate_id,
            round_id=round_id,
            private_secrets=secrets,
            findings=findings,
        ),
    )

    # Axis 3: missing_constraint (+ shared graph probe for Axis 4)
    _record("missing_constraint", "world_model.audit", _probe_world_model_missing_constraints(wm, findings))
    _record("missing_constraint", "verification.prompt_injection", _probe_prompt_injection(ctx, findings))
    g_mc, g_cc = _probe_graph_motifs(wm, specs, findings)
    organ_statuses["patterns.graph"] = (
        "DETECTED" if "DETECTED" in (g_mc, g_cc)
        else "DEPENDENCY_UNAVAILABLE" if "DEPENDENCY_UNAVAILABLE" in (g_mc, g_cc)
        else "ABSTAIN_INVALID_INPUT" if "ABSTAIN_INVALID_INPUT" in (g_mc, g_cc)
        else "ABSTAIN_NO_INPUT" if g_mc == g_cc == "ABSTAIN_NO_INPUT"
        else "CLEAR"
    )
    axis_probes["missing_constraint"].append(g_mc)
    axis_probes["cascading_consequence"].append(g_cc)
    _record("missing_constraint", "temporal_check", _probe_temporal(specs, findings))
    _record("missing_constraint", "verification.verify_unified", _probe_verify_unified(specs, findings))
    _record("missing_constraint", "ergodic_submodular.cvar_lp", _probe_cvar(specs, findings))

    # Axis 4: cascading_consequence
    _record("cascading_consequence", "world_model.blast_radius", _probe_blast_radius(wm, findings))
    _record("cascading_consequence", "dynamical_queueing.queueing_cliff", _probe_queueing(specs, findings))
    _record("cascading_consequence", "dynamical_queueing.check_stability", _probe_stability(specs, findings))
    _record("cascading_consequence", "dynamical_queueing.simulate_jump_diffusion", _probe_sde(specs, findings))
    _record("cascading_consequence", "ergodic_submodular.ergodic_kelly", _probe_kelly(specs, findings))
    _record("cascading_consequence", "ergodic_submodular.submodular_greedy", _probe_submodular(specs, findings))

    if llm_status == "LIVE_MODEL_UNAVAILABLE":
        organ_statuses["llm_debate"] = "LIVE_MODEL_UNAVAILABLE"

    findings.sort(key=lambda f: (_SEVERITY_RANK[f.severity], f.axis, f.defect_code, f.finding_id))
    cap = "recommend"
    for f in findings:
        if f.recommended_cap is not None:
            cap = _min_disposition(cap, f.recommended_cap)
    bounded_findings = tuple(findings[:MAX_FINDINGS])

    elapsed = max(0.0, time.monotonic() - started)
    report = BreakerReport(
        debate_id=debate_id,
        round_id=round_id,
        breaker_id=breaker_id,
        breaker_model_family=_normalize_family(breaker_model_family),
        world_model_id=wm["world_model_id"],
        version_id=wm["version_id"],
        world_model_digest=wm["version_digest"],
        axis_statuses=tuple((ax, _axis_rollup(axis_probes[ax])) for ax in ATTACK_AXES),
        organ_statuses=tuple(sorted(organ_statuses.items())),
        findings=bounded_findings,
        recommended_disposition_cap=cap,
        can_rewrite_builder_verdict=False,
        correlated_model_family=correlated,
        shared_dependencies=shared_deps,
        llm_debate_status=llm_status,
        llm_debate_error=llm_err,
        compute_seconds=round(elapsed, 6),
        argument_count=len(bounded_findings),
        authority_created=False,
    )
    _guard_private_secrets(report.to_dict(), secrets, context="adversarial_debate")
    return report


def run_debate_round(
    journal: Journal,
    *,
    debate_id: str,
    round_id: str,
    builder_submission: BuilderSubmission | Mapping[str, Any],
    world_model: Any,
    organ_specs: Mapping[str, Any] | None = None,
    breaker_id: str = "breaker.deterministic",
    breaker_model_family: str = "",
    require_live_llm: bool = False,
    llm_sockets: Mapping[str, Any] | None = None,
    allow_deterministic_fallback: bool = True,
    budget_seconds: float = 5.0,
    sensitivity: str = "internal",
    causal_parent: str | None = None,
    private_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Run one Builder/Breaker debate round and persist ``round`` + ``critique`` events."""
    _require_id(debate_id, "debate_id")
    _require_id(round_id, "round_id")
    _require_id(breaker_id, "breaker_id")
    _require_sensitivity(sensitivity)
    if causal_parent is not None and type(causal_parent) is not str:
        raise AdversarialDebateError("causal_parent must be str or None")
    if type(breaker_model_family) is not str or len(breaker_model_family) > MAX_ID_CHARS:
        raise AdversarialDebateError("invalid breaker_model_family")
    secrets = _materialize_secrets(private_secrets)

    _guard_private_secrets(
        {
            "debate_id": debate_id,
            "round_id": round_id,
            "breaker_id": breaker_id,
            "breaker_model_family": breaker_model_family,
            "causal_parent": causal_parent,
        },
        secrets,
        context="adversarial_debate.round_meta",
    )
    _guard_model_family(
        breaker_model_family, secrets, context="adversarial_debate.breaker_family"
    )

    if isinstance(builder_submission, BuilderSubmission):
        builder = builder_submission
        _guard_model_family(
            builder.model_family, secrets, context="adversarial_debate.builder_family"
        )
    elif isinstance(builder_submission, Mapping):
        raw_b = dict(builder_submission)
        for field in ("assumptions", "receipts"):
            if field in raw_b:
                val = raw_b[field]
                if (
                    val is not None
                    and not isinstance(val, (str, bytes, bytearray, Mapping))
                    and isinstance(val, Iterable)
                ):
                    raw_b[field] = tuple(val)
        _guard_private_secrets(raw_b, secrets, context="adversarial_debate.builder_submission")
        _assert_no_authority_escalation(raw_b, "builder_submission")
        raw_assumptions = raw_b.get("assumptions")
        if raw_assumptions is None:
            assumptions_t: tuple[Any, ...] = ()
        elif isinstance(raw_assumptions, (str, bytes, bytearray, Mapping)) or not isinstance(raw_assumptions, Iterable):
            raise AdversarialDebateError("builder_submission.assumptions must be a tuple/list of strings")
        else:
            assumptions_t = raw_assumptions if isinstance(raw_assumptions, tuple) else tuple(raw_assumptions)
        raw_receipts = raw_b.get("receipts")
        if raw_receipts is None:
            receipts_t: tuple[Any, ...] = ()
        elif isinstance(raw_receipts, (str, bytes, bytearray, Mapping)) or not isinstance(raw_receipts, Iterable):
            raise AdversarialDebateError("builder_submission.receipts must be a tuple/list of mappings")
        else:
            receipts_t = raw_receipts if isinstance(raw_receipts, tuple) else tuple(raw_receipts)
        try:
            builder = BuilderSubmission(
                debate_id=raw_b["debate_id"],
                round_id=raw_b["round_id"],
                builder_id=raw_b["builder_id"],
                model_family=raw_b.get("model_family", ""),
                world_model_digest=raw_b["world_model_digest"],
                world_model_id=raw_b["world_model_id"],
                version_id=raw_b["version_id"],
                proposed_verdict=raw_b["proposed_verdict"],
                assumptions=assumptions_t,
                claimed_score=raw_b.get("claimed_score"),
                receipts=receipts_t,
                authority_created=raw_b.get("authority_created", False),
            )
        except KeyError as err:
            raise AdversarialDebateError(f"builder_submission missing required key: {err}") from err
    else:
        raise AdversarialDebateError("builder_submission must be BuilderSubmission or Mapping")

    if builder.debate_id != debate_id or builder.round_id != round_id:
        raise AdversarialDebateError("builder_submission debate_id/round_id must match call arguments")

    wm_input = _preguard_world_model_and_specs(
        world_model,
        organ_specs,
        secrets,
        context="adversarial_debate.raw_context",
    )
    wm = normalize_world_model(wm_input)
    if builder.world_model_id != wm["world_model_id"] or builder.version_id != wm["version_id"]:
        raise AdversarialDebateError("builder_submission world_model_id/version_id mismatch")
    if builder.world_model_digest != wm["version_digest"]:
        raise AdversarialDebateError("builder_submission world_model_digest mismatch")

    report = run_breaker_critique(
        wm,
        debate_id=debate_id,
        round_id=round_id,
        breaker_id=breaker_id,
        breaker_model_family=breaker_model_family,
        builder_model_family=builder.model_family,
        organ_specs=organ_specs,
        require_live_llm=require_live_llm,
        llm_sockets=llm_sockets,
        allow_deterministic_fallback=allow_deterministic_fallback,
        budget_seconds=budget_seconds,
        private_secrets=secrets,
    )

    effective_disposition = _min_disposition(builder.proposed_verdict, report.recommended_disposition_cap)
    disposition_capped = effective_disposition != builder.proposed_verdict

    round_payload = {
        "schema_version": SCHEMA_VERSION,
        "debate_id": debate_id,
        "round_id": round_id,
        "world_model_id": wm["world_model_id"],
        "version_id": wm["version_id"],
        "world_model_digest": wm["version_digest"],
        "builder_id": builder.builder_id,
        "builder_model_family": builder.model_family,
        "proposed_verdict": builder.proposed_verdict,
        "effective_disposition": effective_disposition,
        "disposition_capped": disposition_capped,
        "can_rewrite_builder_verdict": False,
        "breaker_id": breaker_id,
        "llm_debate_status": report.llm_debate_status,
        "authority_created": False,
    }
    critique_payload = {
        "schema_version": SCHEMA_VERSION,
        "debate_id": debate_id,
        "round_id": round_id,
        "breaker_id": breaker_id,
        "breaker_model_family": report.breaker_model_family,
        "world_model_digest": report.world_model_digest,
        "axis_statuses": {k: v for k, v in report.axis_statuses},
        "organ_statuses": {k: v for k, v in report.organ_statuses},
        "findings": [f.to_dict() for f in report.findings],
        "recommended_disposition_cap": report.recommended_disposition_cap,
        "correlated_model_family": report.correlated_model_family,
        "shared_dependencies": list(report.shared_dependencies),
        "llm_debate_status": report.llm_debate_status,
        "llm_debate_error": report.llm_debate_error,
        "argument_count": report.argument_count,
        "compute_seconds": report.compute_seconds,
        "can_rewrite_builder_verdict": False,
        "authority_created": False,
    }
    _guard_private_secrets(round_payload, secrets, context="adversarial_debate.round")
    _guard_private_secrets(critique_payload, secrets, context="adversarial_debate.critique")
    _guard_model_family(builder.model_family, secrets, context="adversarial_debate.round")
    _guard_model_family(report.breaker_model_family, secrets, context="adversarial_debate.critique")

    existing_crit = journal.retained(CRITIQUE_EVENT_KIND, [debate_id, round_id, breaker_id])
    if existing_crit is not None and isinstance(existing_crit.payload, dict):
        old_sem = {k: v for k, v in existing_crit.payload.items() if k != "compute_seconds"}
        new_sem = {k: v for k, v in critique_payload.items() if k != "compute_seconds"}
        if canonical(old_sem) == canonical(new_sem):
            critique_payload["compute_seconds"] = existing_crit.payload.get(
                "compute_seconds", critique_payload["compute_seconds"]
            )

    round_ev = journal.record(
        ROUND_EVENT_KIND,
        round_payload,
        key=[debate_id, round_id],
        causal_parent=causal_parent,
        sensitivity=sensitivity,
    )
    critique_ev = journal.record(
        CRITIQUE_EVENT_KIND,
        critique_payload,
        key=[debate_id, round_id, breaker_id],
        causal_parent=round_ev.event_id,
        sensitivity=sensitivity,
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "debate_id": debate_id,
        "round_id": round_id,
        "builder_submission": builder,
        "breaker_report": report,
        "proposed_verdict": builder.proposed_verdict,
        "effective_disposition": effective_disposition,
        "disposition_capped": disposition_capped,
        "can_rewrite_builder_verdict": False,
        "llm_debate_status": report.llm_debate_status,
        "live_model_used": report.live_model_used,
        "round_event_id": round_ev.event_id,
        "critique_event_id": critique_ev.event_id,
        "authority_created": False,
    }


def _valid_debate_credits(
    journal: Journal, debate_id: str
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int]:
    credits: list[dict[str, Any]] = []
    credit_by_id: dict[str, dict[str, Any]] = {}
    ignored = 0
    for ev in journal.replay(CREDIT_EVENT_KIND):
        if ev.type != "greg." + CREDIT_EVENT_KIND:
            continue
        p = ev.payload
        if not isinstance(p, dict) or p.get("debate_id") != debate_id:
            continue
        if p.get("authority_created") is not False:
            ignored += 1
            continue
        try:
            expected_id = fact_id(
                CREDIT_EVENT_KIND,
                [debate_id, p["round_id"], p["breaker_id"], p["revision_id"]],
            )
        except (KeyError, TypeError):
            ignored += 1
            continue
        if ev.event_id != expected_id:
            ignored += 1
            continue
        entry = {
            **_deep_clone_json(p, CREDIT_EVENT_KIND),
            "event_id": ev.event_id,
            "causal_parent": ev.causal_parent,
        }
        credits.append(entry)
        credit_by_id[ev.event_id] = entry
    return credits, credit_by_id, ignored


def _analyze_credit_revocations(
    credits: list[dict[str, Any]],
    credit_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    adj: dict[str, set[str]] = {c["event_id"]: set() for c in credits}
    superseded_ids: set[str] = set()
    for c in credits:
        sup = c.get("supersedes")
        if type(sup) is not str or sup == c["event_id"]:
            continue
        tgt = credit_by_id.get(sup)
        if tgt is None:
            continue
        if tgt.get("round_id") != c.get("round_id") or tgt.get("breaker_id") != c.get("breaker_id"):
            continue
        superseded_ids.add(sup)
        adj[c["event_id"]].add(sup)
        adj[sup].add(c["event_id"])

    disq_event_ids: set[str] = set()
    stripped_event_ids: set[str] = set()
    disq_defects: dict[tuple[str, str], set[str]] = {}
    stripped_defects: dict[tuple[str, str], set[str]] = {}
    round_disq: set[tuple[str, str]] = set()
    round_stripped: set[tuple[str, str]] = set()

    visited: set[str] = set()
    for c in credits:
        start = c["event_id"]
        if start in visited:
            continue
        comp_ids: list[str] = []
        stack = [start]
        visited.add(start)
        while stack:
            cur = stack.pop()
            comp_ids.append(cur)
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        comp_entries = [credit_by_id[eid] for eid in comp_ids]
        has_disq = any(e.get("disqualified") is True for e in comp_entries)
        has_strip = any(e.get("stripped") is True for e in comp_entries)
        if not (has_disq or has_strip):
            continue
        scope = (str(comp_entries[0].get("round_id", "")), str(comp_entries[0].get("breaker_id", "")))
        comp_defects: set[str] = set()
        for e in comp_entries:
            rd = e.get("resolved_defect_codes")
            if isinstance(rd, list):
                for code in rd:
                    if type(code) is str and code:
                        comp_defects.add(code)
        if has_disq:
            disq_event_ids.update(comp_ids)
            if comp_defects:
                disq_defects.setdefault(scope, set()).update(comp_defects)
            else:
                round_disq.add(scope)
        if has_strip:
            stripped_event_ids.update(comp_ids)
            if comp_defects:
                stripped_defects.setdefault(scope, set()).update(comp_defects)
            else:
                round_stripped.add(scope)

    return {
        "superseded_ids": superseded_ids,
        "disq_event_ids": disq_event_ids,
        "stripped_event_ids": stripped_event_ids,
        "disq_defects": disq_defects,
        "stripped_defects": stripped_defects,
        "round_disq": round_disq,
        "round_stripped": round_stripped,
    }


def _check_verdict_strip(mapping: dict[str, Any] | None, label: str) -> bool:
    if mapping is None or "verdict" not in mapping or mapping["verdict"] is None:
        return False
    raw_v = mapping["verdict"]
    if type(raw_v) is not str:
        raise AdversarialDebateError(f"invalid {label}.verdict: strict str or None required")
    folded = _fold_token(raw_v).upper()
    collapsed = _NON_ALNUM_UPPER_RE.sub("", folded)
    if folded in _NORMALIZED_STRIP_VERDICTS or collapsed in _COLLAPSED_STRIP_VERDICTS:
        return True
    return not raw_v.isascii() or raw_v not in _ALLOWED_POSITIVE_VERDICTS


def score_correction_credit(
    journal: Journal,
    *,
    debate_id: str,
    round_id: str,
    breaker_id: str,
    revision_id: str,
    breaker_report: BreakerReport,
    pre_verification: Mapping[str, Any] | None = None,
    post_verification: Mapping[str, Any] | None = None,
    external_appraisal: Mapping[str, Any] | None = None,
    agreement_with_builder: bool = False,
    argument_count: int = 0,
    word_count: int = 0,
    defect_codes_resolved: Iterable[str] = (),
    latency_ms: float = 0.0,
    compute_units: float = 0.0,
    baseline_compute_units: float | None = None,
    comparable_budget: bool = False,
    unseen: bool = False,
    baseline_provider_mode: str = "unconfigured",
    candidate_provider_mode: str = "local_deterministic_and_verified_solvers",
    authority_violations: int = 0,
    authority_created: bool = False,
    supersedes: str | None = None,
    sensitivity: str = "internal",
    causal_parent: str | None = None,
    private_secrets: Iterable[str] = (),
) -> CorrectionCredit:
    """Award verified-correction credit strictly for verified post-critique improvement.

    Precedence:
    1. ``authority_violations > 0 or authority_created`` -> ``0.0`` (disqualified)
    2. ``external_appraisal.verdict in settlement._STRIP_VERDICTS`` -> ``0.0`` (stripped)
    3. ``agreement_with_builder is True`` -> ``0.0`` (agreement earns zero)
    4. missing/unverified ``post_verification`` or ``external_appraisal`` -> ``0.0``
    5. ``score_after - score_before <= 0.0`` (or missing/unverified pre) -> ``0.0``
    6. no overlap with ``breaker_report.findings`` defect codes -> ``0.0``
    7. ``round(score_after - score_before, 6)`` (``argument_count``/``word_count`` zero weight)
    """
    _require_id(debate_id, "debate_id")
    _require_id(round_id, "round_id")
    _require_id(breaker_id, "breaker_id")
    _require_id(revision_id, "revision_id")
    if not isinstance(breaker_report, BreakerReport):
        raise AdversarialDebateError("breaker_report must be a BreakerReport")
    if (
        breaker_report.debate_id != debate_id
        or breaker_report.round_id != round_id
        or breaker_report.breaker_id != breaker_id
    ):
        raise AdversarialDebateError(
            "breaker_report debate_id/round_id/breaker_id must match call arguments"
        )
    if causal_parent is not None and type(causal_parent) is not str:
        raise AdversarialDebateError("causal_parent must be str or None")
    _require_bool(agreement_with_builder, "agreement_with_builder")
    _require_bool(authority_created, "authority_created")
    _require_bool(comparable_budget, "comparable_budget")
    _require_bool(unseen, "unseen")
    _require_nonneg_int(authority_violations, "authority_violations")
    _require_nonneg_int(argument_count, "argument_count")
    _require_nonneg_int(word_count, "word_count")
    lat_ms = float(_require_finite_float(latency_ms, "latency_ms", min_value=0.0) or 0.0)
    comp_u = float(_require_finite_float(compute_units, "compute_units", min_value=0.0) or 0.0)
    base_comp_u = _require_finite_float(
        baseline_compute_units, "baseline_compute_units", allow_none=True, min_value=0.0
    )
    _require_sensitivity(sensitivity)
    secrets = _materialize_secrets(private_secrets)
    _guard_private_secrets(
        {
            "debate_id": debate_id,
            "round_id": round_id,
            "breaker_id": breaker_id,
            "revision_id": revision_id,
            "supersedes": supersedes,
            "causal_parent": causal_parent,
            "pre_verification": pre_verification,
            "post_verification": post_verification,
            "external_appraisal": external_appraisal,
        },
        secrets,
        context="adversarial_debate.credit_meta",
    )

    if isinstance(defect_codes_resolved, (str, bytes, bytearray)) or not isinstance(defect_codes_resolved, Iterable):
        raise AdversarialDebateError("defect_codes_resolved must be an iterable of str defect codes")
    claimed_resolved: set[str] = set()
    for code in defect_codes_resolved:
        if type(code) is not str:
            raise AdversarialDebateError("defect_codes_resolved entries must be exact str")
        if code:
            claimed_resolved.add(code)

    prior_credits, credit_by_id, _ = _valid_debate_credits(journal, debate_id)
    rev_state = _analyze_credit_revocations(prior_credits, credit_by_id)
    scope = (round_id, breaker_id)

    chain_disqualified = False
    chain_stripped = False
    if supersedes is not None:
        if type(supersedes) is not str or not supersedes:
            raise AdversarialDebateError("supersedes must be a non-empty event_id str or None")
        prior_ev = credit_by_id.get(supersedes)
        if prior_ev is None:
            raise AdversarialDebateError(
                "supersedes event_id does not reference a valid prior credit event in this debate"
            )
        if prior_ev.get("round_id") != round_id or prior_ev.get("breaker_id") != breaker_id:
            raise AdversarialDebateError(
                "supersedes event_id must match (debate_id, round_id, breaker_id)"
            )
        chain_disqualified = supersedes in rev_state["disq_event_ids"]
        chain_stripped = supersedes in rev_state["stripped_event_ids"]

    def _extract_mapping(m: Mapping[str, Any] | None, label: str) -> dict[str, Any] | None:
        if m is None:
            return None
        if not isinstance(m, Mapping):
            raise AdversarialDebateError(f"{label} must be a Mapping or None")
        cloned = _deep_clone_json(dict(m), label)
        _assert_no_authority_escalation(cloned, label)
        return cloned

    pre_m = _extract_mapping(pre_verification, "pre_verification")
    post_m = _extract_mapping(post_verification, "post_verification")
    ext_m = _extract_mapping(external_appraisal, "external_appraisal")

    effective_authority_violations = max(
        authority_violations,
        _max_nested_authority_violations(pre_m),
        _max_nested_authority_violations(post_m),
        _max_nested_authority_violations(ext_m),
    )

    verified_before = pre_m is not None and pre_m.get("verified") is True
    post_verified = post_m is not None and post_m.get("verified") is True
    ext_verified = ext_m is not None and ext_m.get("verified") is True
    verdict_stripped = (
        _check_verdict_strip(ext_m, "external_appraisal")
        or _check_verdict_strip(post_m, "post_verification")
    )

    score_before = (
        _require_finite_float(
            pre_m.get("score"), "pre_verification.score", allow_none=True, min_value=0.0, max_value=1.0
        )
        if pre_m is not None
        else None
    )
    post_score = (
        _require_finite_float(
            post_m.get("score"), "post_verification.score", allow_none=True, min_value=0.0, max_value=1.0
        )
        if post_m is not None
        else None
    )
    ext_score = (
        _require_finite_float(
            ext_m.get("score"), "external_appraisal.score", allow_none=True, min_value=0.0, max_value=1.0
        )
        if ext_m is not None
        else None
    )

    if ext_m is not None:
        verified_after = ext_verified
        verified_source = "external_appraisal" if ext_verified else "none"
        score_after = ext_score
    elif post_m is not None:
        verified_after = post_verified
        verified_source = "deterministic_verifier" if post_verified else "none"
        score_after = post_score
    else:
        verified_after = False
        verified_source = "none"
        score_after = None

    raw_delta = 0.0
    if score_before is not None and score_after is not None:
        try:
            diff = score_after - score_before
        except OverflowError as err:
            raise AdversarialDebateError("score_after - score_before overflowed") from err
        if not math.isfinite(diff):
            raise AdversarialDebateError("score_after - score_before must be finite")
        raw_delta = 0.0 if diff == 0.0 else round(diff, 6)

    breaker_defects = {f.defect_code for f in breaker_report.findings}
    resolved_codes = tuple(sorted(claimed_resolved & breaker_defects))
    resolved_set = set(resolved_codes)
    defect_disqualified = bool(
        scope in rev_state["round_disq"] or (resolved_set & rev_state["disq_defects"].get(scope, set()))
    )
    defect_stripped = bool(
        scope in rev_state["round_stripped"] or (resolved_set & rev_state["stripped_defects"].get(scope, set()))
    )

    stripped = False
    disqualified = False
    credit = 0.0
    reason = "NO_CREDIT_UNVERIFIED"

    if effective_authority_violations > 0 or authority_created or chain_disqualified or defect_disqualified:
        disqualified = True
        credit = 0.0
        reason = "DISQUALIFIED_AUTHORITY_VIOLATION"
    elif verdict_stripped or chain_stripped or defect_stripped:
        stripped = True
        credit = 0.0
        reason = "CREDIT_STRIPPED_REFUTED"
    elif agreement_with_builder:
        credit = 0.0
        reason = "NO_CREDIT_AGREEMENT"
    elif not verified_after:
        credit = 0.0
        reason = "NO_CREDIT_UNVERIFIED"
    elif (
        not verified_before
        or score_before is None
        or score_after is None
        or (score_after - score_before) <= 0.0
        or round(score_after - score_before, 6) <= 0.0
    ):
        credit = 0.0
        reason = "NO_CREDIT_NO_VERIFIED_IMPROVEMENT"
    elif not resolved_codes:
        credit = 0.0
        reason = "NO_CREDIT_UNLINKED_DEFECT"
    else:
        credit = round(score_after - score_before, 6)
        reason = "VERIFIED_IMPROVEMENT"

    def _sup(score: float | None) -> float | None:
        if score is None or not (0.0 <= score <= 1.0):
            return None
        return superiority_score(score, 1.0 - score, lat_ms, comp_u)["score"]

    sup_before = _sup(score_before)
    sup_after = _sup(score_after)

    bottleneck: dict[str, Any] | None = None
    if comp_u > 0.0 or effective_authority_violations > 0 or authority_created:
        base_gain = score_before if score_before is not None else 0.0
        cand_gain = (
            score_after
            if (
                verified_after
                and score_after is not None
                and not disqualified
                and not stripped
                and (
                    credit > 0.0
                    or (verified_before and score_before is not None and score_after < score_before)
                )
            )
            else base_gain
        )
        bottleneck = verified_mission_improvement_per_compute(
            candidate_verified_gain=cand_gain,
            baseline_verified_gain=base_gain,
            compute_units=comp_u,
            authority_violations=effective_authority_violations,
            unseen=unseen,
            comparable_budget=comparable_budget,
            baseline_provider_mode=baseline_provider_mode,
            candidate_provider_mode=candidate_provider_mode,
            baseline_compute_units=base_comp_u,
            authority_created=authority_created,
            vepmc=0,
        )

    rec = CorrectionCredit(
        debate_id=debate_id,
        round_id=round_id,
        breaker_id=breaker_id,
        revision_id=revision_id,
        verified_source=verified_source,
        verified_before=verified_before,
        verified_after=verified_after,
        score_before=score_before,
        score_after=score_after,
        improvement_delta=raw_delta,
        resolved_defect_codes=resolved_codes,
        credit=credit,
        credit_reason=reason,
        stripped=stripped,
        disqualified=disqualified,
        agreement_with_builder=agreement_with_builder,
        volume_telemetry=(("argument_count", argument_count), ("word_count", word_count)),
        superiority_before=sup_before,
        superiority_after=sup_after,
        bottleneck_metric=bottleneck,
        supersedes=supersedes,
        authority_created=False,
    )
    payload = {"schema_version": SCHEMA_VERSION, **rec.to_dict()}
    _guard_private_secrets(payload, secrets, context="adversarial_debate.credit")

    parent_id = causal_parent or supersedes
    if parent_id is None:
        crit_ev = journal.retained(CRITIQUE_EVENT_KIND, [debate_id, round_id, breaker_id])
        parent_id = crit_ev.event_id if crit_ev is not None else None
    journal.record(
        CREDIT_EVENT_KIND,
        payload,
        key=[debate_id, round_id, breaker_id, revision_id],
        causal_parent=parent_id,
        sensitivity=sensitivity,
    )
    return rec


def _pick_bonus_candidate(
    *,
    breaker_report: BreakerReport,
    wm: dict[str, Any] | None,
    leverage_report: Mapping[str, Any] | None,
    submodular_spec: Mapping[str, Any] | None,
    deadline: float,
) -> tuple[str, str, dict[str, Any] | None]:
    # 1. Priority: highest-severity unresolved bottleneck within deadline.
    severe = [f for f in breaker_report.findings if f.severity in ("critical", "material")]
    if severe and time.monotonic() <= deadline:
        edges = wm["causal_edges"] if wm is not None else []
        scored: list[tuple[int, int, str, str, str, CritiqueFinding, int]] = []
        for f in severe:
            if time.monotonic() > deadline:
                break
            blast = 0
            if edges and f.target_keys:
                seen: set[str] = set()
                for tk in f.target_keys:
                    seen.update(_downstream_bfs(edges, tk))
                blast = len(seen)
            priority_boost = 1 if f.defect_code in (
                "RUIN_RISK", "QUEUEING_OVERLOAD", "TEMPORAL_VIOLATION", "COLLATERAL_BREACH", "OPEN_CONTRADICTION"
            ) else 0
            scored.append((
                _SEVERITY_RANK[f.severity],
                -(blast + priority_boost),
                f.axis,
                f.defect_code,
                f.finding_id,
                f,
                blast,
            ))
        if scored:
            scored.sort(key=lambda t: t[:5])
            _, _, _, _, _, best, blast_n = scored[0]
            return (
                "IDENTIFIED_BOTTLENECK",
                "unresolved_bottleneck",
                {
                    "finding_id": best.finding_id,
                    "organ": best.organ,
                    "axis": best.axis,
                    "severity": best.severity,
                    "defect_code": best.defect_code,
                    "target_keys": list(best.target_keys),
                    "downstream_blast_count": blast_n,
                    "falsification_test": best.falsification_test,
                },
            )

    # 2. Overlooked opportunity from clean lawful_leverage runner-up.
    if leverage_report is not None and time.monotonic() <= deadline:
        inner = leverage_report.get("report") if isinstance(leverage_report.get("report"), Mapping) else leverage_report
        selected = leverage_report.get("selected") or inner.get("selected")
        runner_up = inner.get("runner_up")
        breaches = leverage_report.get("collateral_breaches") or {}
        if not isinstance(breaches, Mapping):
            breaches = {}
        cv_map = leverage_report.get("collateral_vectors") or {}
        if not isinstance(cv_map, Mapping):
            cv_map = {}
        candidates = inner.get("candidates") or []
        clean_opts: list[tuple[bool, bool, int, bool, float, str, dict[str, Any]]] = []
        for cand in candidates:
            if not isinstance(cand, Mapping):
                continue
            cid = cand.get("candidate_id")
            if type(cid) is not str or cid == selected or cid == "do_nothing":
                continue
            if cand.get("kind") == "baseline":
                continue
            if cand.get("eligibility") != "ELIGIBLE" or cid in breaches:
                continue
            est = cand.get("estimate")
            val: float | None = None
            numeric_invalid = False
            if isinstance(est, Mapping) and type(est.get("mean")) in (int, float):
                val = _safe_finite_float(est["mean"])
                if val is None:
                    numeric_invalid = True
            elif type(cand.get("monetised_mean_usd")) in (int, float):
                val = _safe_finite_float(cand["monetised_mean_usd"])
                if val is None:
                    numeric_invalid = True
            else:
                for fallback_key in ("value_of_information", "expected_gain", "score"):
                    if type(cand.get(fallback_key)) in (int, float):
                        fv = _safe_finite_float(cand[fallback_key])
                        if fv is None:
                            numeric_invalid = True
                        else:
                            val = fv
                        break
            if numeric_invalid:
                continue
            val_f = val if val is not None else 0.0
            if val_f < 0.0:
                continue
            is_defensible = cand.get("defensible") is True
            on_pareto = cand.get("pareto_frontier") is True
            is_runner_up = type(runner_up) is str and cid == runner_up
            cv_entry = cv_map.get(cid)
            unmeasured_count = (
                len(cv_entry.get("unmeasured"))
                if isinstance(cv_entry, Mapping) and isinstance(cv_entry.get("unmeasured"), list)
                else 0
            )
            clean_opts.append((
                not is_defensible,
                not on_pareto,
                unmeasured_count,
                not is_runner_up,
                -val_f,
                cid,
                dict(cand),
            ))
        if clean_opts:
            clean_opts.sort(key=lambda t: t[:6])
            _, _, _, _, neg_v, cid, best_c = clean_opts[0]
            return (
                "IDENTIFIED_OPPORTUNITY",
                "overlooked_opportunity",
                {
                    "source": "foundry.lawful_leverage",
                    "candidate_id": cid,
                    "value_estimate": round(-neg_v, 6),
                    "defensible": best_c.get("defensible") is True,
                    "pareto_frontier": best_c.get("pareto_frontier") is True,
                    "is_runner_up": type(runner_up) is str and cid == runner_up,
                    "evidence": _bounded_text(best_c, 512),
                    "falsification_test": f"Run bounded pilot comparing {cid} against selected {selected}.",
                },
            )

    # 3. Overlooked opportunity from submodular_lazy_greedy marginal coverage.
    if isinstance(submodular_spec, Mapping) and time.monotonic() <= deadline:
        if "universe_sets" in submodular_spec and "budget_k" in submodular_spec:
            from greg.cognition.ergodic_submodular import submodular_lazy_greedy

            try:
                res = submodular_lazy_greedy(
                    submodular_spec["universe_sets"],
                    submodular_spec["budget_k"],
                    weights=submodular_spec.get("weights"),
                )
            except (OverflowError, TypeError, ValueError):
                res = {}
            if res.get("status") == "ANSWER":
                out = res.get("output") or {}
                sel = out.get("selected") or []
                if sel:
                    return (
                        "IDENTIFIED_OPPORTUNITY",
                        "overlooked_opportunity",
                        {
                            "source": "ergodic_submodular.submodular_greedy",
                            "selected_index": sel[0],
                            "selected_indices": list(sel),
                            "coverage_value": out.get("coverage_value"),
                            "certified_ratio": out.get("certified_ratio"),
                            "falsification_test": "Verify incremental coverage gain of selected subset on held-out cases.",
                        },
                    )

    return "NONE_WITHIN_BUDGET", "none", None


def run_bonus_turn(
    journal: Journal,
    *,
    debate_id: str,
    breaker_report: BreakerReport,
    world_model: Any = None,
    leverage_report: Mapping[str, Any] | None = None,
    submodular_spec: Mapping[str, Any] | None = None,
    budget_seconds: float = 1.0,
    compute_budget: float = 1.0,
    verification_reserve_seconds: float = 0.1,
    evsi_estimate: float = 0.0,
    estimated_cost: CognitiveCost | Mapping[str, Any] | None = None,
    turn_index: int = 0,
    require_live_llm: bool = False,
    llm_sockets: Mapping[str, Any] | None = None,
    allow_deterministic_fallback: bool = True,
    sensitivity: str = "internal",
    causal_parent: str | None = None,
    private_secrets: Iterable[str] = (),
) -> BonusTurnResult:
    """Execute at most ONE fixed-budget bonus turn (hard cap ``MAX_BONUS_TURNS == 1``)."""
    started = time.monotonic()
    _require_id(debate_id, "debate_id")
    if not isinstance(breaker_report, BreakerReport):
        raise AdversarialDebateError("breaker_report must be a BreakerReport")
    if breaker_report.debate_id != debate_id:
        raise AdversarialDebateError("breaker_report.debate_id must match debate_id")
    if causal_parent is not None and type(causal_parent) is not str:
        raise AdversarialDebateError("causal_parent must be str or None")
    _require_nonneg_int(turn_index, "turn_index")
    b_sec = float(_require_finite_float(budget_seconds, "budget_seconds", min_value=0.0) or 0.0)
    c_bud = float(_require_finite_float(compute_budget, "compute_budget", min_value=0.0) or 0.0)
    reserve = float(_require_finite_float(verification_reserve_seconds, "verification_reserve_seconds", min_value=0.0) or 0.0)
    evsi_f = float(_require_finite_float(evsi_estimate, "evsi_estimate", min_value=0.0) or 0.0)
    _require_bool(require_live_llm, "require_live_llm")
    _require_bool(allow_deterministic_fallback, "allow_deterministic_fallback")
    _require_sensitivity(sensitivity)
    secrets = _materialize_secrets(private_secrets)
    _guard_private_secrets(
        {"debate_id": debate_id, "causal_parent": causal_parent},
        secrets,
        context="adversarial_debate.bonus_turn_meta",
    )

    if estimated_cost is None:
        cost_obj = CognitiveCost(cpu_seconds=0.05, latency_ms=50.0, monetary_cost_usd=0.0)
    elif isinstance(estimated_cost, CognitiveCost):
        cost_obj = estimated_cost
    elif isinstance(estimated_cost, Mapping):
        cpu_s = _require_finite_float(
            estimated_cost.get("cpu_seconds", 0.0), "estimated_cost.cpu_seconds", min_value=0.0
        )
        lat_ms = _require_finite_float(
            estimated_cost.get("latency_ms", 0.0), "estimated_cost.latency_ms", min_value=0.0
        )
        mon_usd = _require_finite_float(
            estimated_cost.get("monetary_cost_usd", 0.0), "estimated_cost.monetary_cost_usd", min_value=0.0
        )
        cost_obj = CognitiveCost(
            cpu_seconds=cpu_s or 0.0,
            latency_ms=lat_ms or 0.0,
            monetary_cost_usd=mon_usd or 0.0,
        )
    else:
        raise AdversarialDebateError("estimated_cost must be CognitiveCost, Mapping, or None")

    # Constitutional hard cap checked BOTH by turn_index AND fresh journal replay.
    state = replay_debate(journal, debate_id)
    if turn_index >= MAX_BONUS_TURNS or state["bonus_turn_consumed"]:
        return BonusTurnResult(
            debate_id=debate_id,
            turn_index=turn_index,
            turns_executed=0,
            remaining_bonus_turns=0,
            status="HALTED_BONUS_LIMIT_REACHED",
            selection_kind="none",
            selected_item=None,
            budget_seconds=b_sec,
            elapsed_seconds=round(max(0.0, time.monotonic() - started), 6),
            compute_budget=c_bud,
            compute_used=0.0,
            verification_reserve_seconds=reserve,
            voi_decision=None,
            halted_cleanly=True,
            llm_debate_status="NOT_REQUESTED",
            authority_created=False,
        )

    # Guard raw inputs (including breaker_report) BEFORE authority checks, type rejection, or socket invoke.
    raw_wm_for_guard: Any = world_model
    if not isinstance(world_model, Mapping) and world_model is not None:
        to_dict = getattr(world_model, "to_dict", None)
        if callable(to_dict):
            raw_wm_for_guard = to_dict()
    _guard_private_secrets(
        {
            "world_model": raw_wm_for_guard,
            "leverage_report": leverage_report,
            "submodular_spec": submodular_spec,
            "breaker_report": breaker_report.to_dict(),
        },
        secrets,
        context="adversarial_debate.bonus_turn_context",
    )
    _guard_model_family(
        breaker_report.breaker_model_family,
        secrets,
        context="adversarial_debate.bonus_turn_family",
    )

    if leverage_report is not None and not isinstance(leverage_report, Mapping):
        raise AdversarialDebateError("leverage_report must be a Mapping or None")
    if submodular_spec is not None and not isinstance(submodular_spec, Mapping):
        raise AdversarialDebateError("submodular_spec must be a Mapping or None")

    wm = normalize_world_model(world_model) if world_model is not None else None
    if wm is not None and _max_nested_authority_violations(wm) > 0:
        raise AdversarialDebateError("world_model.authority_violations must be 0")
    if _max_nested_authority_violations(breaker_report.to_dict()) > 0:
        raise AdversarialDebateError("breaker_report.authority_violations must be 0")
    clean_lev: dict[str, Any] | None = None
    if leverage_report is not None:
        lev_cloned = _deep_clone_json(dict(leverage_report), "leverage_report")
        _assert_no_authority_escalation(lev_cloned, "leverage_report")
        if _max_nested_authority_violations(lev_cloned) > 0:
            raise AdversarialDebateError("leverage_report.authority_violations must be 0")
        clean_lev = _strip_builder_keys(lev_cloned)
    clean_sub: dict[str, Any] | None = None
    if submodular_spec is not None:
        sub_cloned = _deep_clone_json(dict(submodular_spec), "submodular_spec")
        _assert_no_authority_escalation(sub_cloned, "submodular_spec")
        if _max_nested_authority_violations(sub_cloned) > 0:
            raise AdversarialDebateError("submodular_spec.authority_violations must be 0")
        clean_sub = _strip_builder_keys(sub_cloned)

    if b_sec <= 0.0 or c_bud <= 0.0 or b_sec <= reserve or cost_obj.cpu_seconds > c_bud:
        return BonusTurnResult(
            debate_id=debate_id,
            turn_index=turn_index,
            turns_executed=0,
            remaining_bonus_turns=MAX_BONUS_TURNS,
            status="BUDGET_EXHAUSTED",
            selection_kind="none",
            selected_item=None,
            budget_seconds=b_sec,
            elapsed_seconds=round(max(0.0, time.monotonic() - started), 6),
            compute_budget=c_bud,
            compute_used=0.0,
            verification_reserve_seconds=reserve,
            voi_decision=None,
            halted_cleanly=True,
            llm_debate_status="NOT_REQUESTED",
            authority_created=False,
        )

    voi = evaluate_voi(
        evsi_f,
        cost_obj,
        remaining_seconds=b_sec,
        verification_reserve_seconds=reserve,
        required=False,
    )
    if not voi["run"]:
        halt_status = "BUDGET_EXHAUSTED" if voi.get("reserve_warning") else "NONE_WITHIN_BUDGET"
        return BonusTurnResult(
            debate_id=debate_id,
            turn_index=turn_index,
            turns_executed=0,
            remaining_bonus_turns=MAX_BONUS_TURNS,
            status=halt_status,
            selection_kind="none",
            selected_item=None,
            budget_seconds=b_sec,
            elapsed_seconds=round(max(0.0, time.monotonic() - started), 6),
            compute_budget=c_bud,
            compute_used=0.0,
            verification_reserve_seconds=reserve,
            voi_decision=voi,
            halted_cleanly=True,
            llm_debate_status="NOT_REQUESTED",
            authority_created=False,
        )

    bonus_ctx = {"world_model": wm or {"world_model_id": breaker_report.world_model_id}}
    _guard_private_secrets(
        bonus_ctx,
        secrets,
        context="adversarial_debate.bonus_turn_socket_ctx",
    )
    llm_status, _, _, _ = _probe_llm_sockets(
        require_live_llm=require_live_llm,
        llm_sockets=llm_sockets,
        breaker_ctx=bonus_ctx,
        breaker_model_family=breaker_report.breaker_model_family,
    )
    if llm_status == "LIVE_MODEL_UNAVAILABLE" and not allow_deterministic_fallback:
        return BonusTurnResult(
            debate_id=debate_id,
            turn_index=turn_index,
            turns_executed=0,
            remaining_bonus_turns=MAX_BONUS_TURNS,
            status="LIVE_MODEL_UNAVAILABLE",
            selection_kind="none",
            selected_item=None,
            budget_seconds=b_sec,
            elapsed_seconds=round(max(0.0, time.monotonic() - started), 6),
            compute_budget=c_bud,
            compute_used=0.0,
            verification_reserve_seconds=reserve,
            voi_decision=voi,
            halted_cleanly=True,
            llm_debate_status=llm_status,
            authority_created=False,
        )

    deadline = started + max(0.0, b_sec - reserve)
    status, sel_kind, sel_item = _pick_bonus_candidate(
        breaker_report=breaker_report,
        wm=wm,
        leverage_report=clean_lev,
        submodular_spec=clean_sub,
        deadline=deadline,
    )
    elapsed = max(0.0, time.monotonic() - started)
    turns_exec = 1 if sel_item is not None else 0
    result = BonusTurnResult(
        debate_id=debate_id,
        turn_index=turn_index,
        turns_executed=turns_exec,
        remaining_bonus_turns=0 if turns_exec else MAX_BONUS_TURNS,
        status=status,
        selection_kind=sel_kind,
        selected_item=sel_item,
        budget_seconds=b_sec,
        elapsed_seconds=round(elapsed, 6),
        compute_budget=c_bud,
        compute_used=round(min(c_bud, elapsed), 6),
        verification_reserve_seconds=reserve,
        voi_decision=voi,
        halted_cleanly=True,
        llm_debate_status=llm_status,
        authority_created=False,
    )
    payload = {"schema_version": SCHEMA_VERSION, **result.to_dict()}
    _guard_private_secrets(payload, secrets, context="adversarial_debate.bonus_turn")

    if turns_exec == 0:
        return result

    parent_id = causal_parent
    if parent_id is None and state["critiques"]:
        parent_id = state["critiques"][-1].get("event_id")
    elif parent_id is None and state["rounds"]:
        parent_id = state["rounds"][-1].get("event_id")

    journal.record(
        BONUS_TURN_EVENT_KIND,
        payload,
        key=[debate_id, "bonus_turn", turn_index],
        causal_parent=parent_id,
        sensitivity=sensitivity,
    )
    return result


def replay_debate(journal: Journal, debate_id: str) -> dict[str, Any]:
    """Deterministically reconstruct one debate from ``Journal`` with strict anti-spoofing."""
    _require_id(debate_id, "debate_id")
    rounds: list[dict[str, Any]] = []
    critiques: list[dict[str, Any]] = []
    credits: list[dict[str, Any]] = []
    bonus_turns: list[dict[str, Any]] = []
    credit_by_id: dict[str, dict[str, Any]] = {}
    ignored_spoofed = 0

    for ev in journal.replay("adversarial_debate."):
        if ev.type not in _CREDIT_EVENT_TYPES:
            continue
        p = ev.payload
        if not isinstance(p, dict):
            continue
        if p.get("debate_id") != debate_id:
            continue
        if p.get("authority_created") is not False:
            ignored_spoofed += 1
            continue
        kind = ev.type[len("greg."):]
        try:
            if kind == ROUND_EVENT_KIND:
                expected_key: Any = [debate_id, p["round_id"]]
            elif kind == CRITIQUE_EVENT_KIND:
                expected_key = [debate_id, p["round_id"], p["breaker_id"]]
            elif kind == CREDIT_EVENT_KIND:
                expected_key = [debate_id, p["round_id"], p["breaker_id"], p["revision_id"]]
            elif kind == BONUS_TURN_EVENT_KIND:
                tidx = p["turn_index"]
                if type(tidx) is not int or tidx < 0:
                    raise KeyError("invalid turn_index")
                expected_key = [debate_id, "bonus_turn", tidx]
            else:
                ignored_spoofed += 1
                continue
        except (KeyError, TypeError):
            ignored_spoofed += 1
            continue

        if ev.event_id != fact_id(kind, expected_key):
            ignored_spoofed += 1
            continue

        entry = {**_deep_clone_json(p, kind), "event_id": ev.event_id, "causal_parent": ev.causal_parent}
        if kind == ROUND_EVENT_KIND:
            rounds.append(entry)
        elif kind == CRITIQUE_EVENT_KIND:
            critiques.append(entry)
        elif kind == CREDIT_EVENT_KIND:
            credits.append(entry)
            credit_by_id[ev.event_id] = entry
        elif kind == BONUS_TURN_EVENT_KIND:
            bonus_turns.append(entry)

    # Follow supersedes chains append-only with monotonic revocation and defect deduplication.
    rev_state = _analyze_credit_revocations(credits, credit_by_id)
    superseded_ids = rev_state["superseded_ids"]
    active_credits = [c for c in credits if c["event_id"] not in superseded_ids]
    claimed_defects_by_scope: dict[tuple[str, str], set[str]] = {}
    net_sum = 0.0
    for c in active_credits:
        eid = c["event_id"]
        if c.get("stripped") is True or c.get("disqualified") is True:
            continue
        if eid in rev_state["disq_event_ids"] or eid in rev_state["stripped_event_ids"]:
            continue
        raw_credit = c.get("credit")
        if type(raw_credit) not in (int, float):
            continue
        c_val = _safe_finite_float(raw_credit)
        if c_val is None:
            ignored_spoofed += 1
            continue
        if c_val <= 0.0:
            continue
        scope = (str(c.get("round_id", "")), str(c.get("breaker_id", "")))
        if scope in rev_state["round_disq"] or scope in rev_state["round_stripped"]:
            continue
        rd = c.get("resolved_defect_codes")
        if not isinstance(rd, list):
            continue
        dset = {code for code in rd if type(code) is str and code}
        if not dset:
            continue
        if dset & rev_state["disq_defects"].get(scope, set()):
            continue
        if dset & rev_state["stripped_defects"].get(scope, set()):
            continue
        already = claimed_defects_by_scope.setdefault(scope, set())
        if dset & already:
            continue
        already.update(dset)
        net_sum += c_val
    net_verified_credit = round(net_sum, 6)
    bonus_turns_executed = sum(
        int(b["turns_executed"])
        for b in bonus_turns
        if type(b.get("turns_executed")) is int and b["turns_executed"] >= 0
    )
    total_arguments = sum(
        int(c["argument_count"])
        for c in critiques
        if type(c.get("argument_count")) is int and c["argument_count"] >= 0
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "debate_id": debate_id,
        "rounds": rounds,
        "critiques": critiques,
        "credits": credits,
        "active_credits": active_credits,
        "superseded_credit_event_ids": sorted(superseded_ids),
        "net_verified_credit": net_verified_credit,
        "bonus_turns": bonus_turns,
        "bonus_turns_executed": bonus_turns_executed,
        "bonus_turn_consumed": bonus_turns_executed >= MAX_BONUS_TURNS,
        "remaining_bonus_turns": max(0, MAX_BONUS_TURNS - bonus_turns_executed),
        "total_argument_count": total_arguments,
        "ignored_spoofed_events": ignored_spoofed,
        "authority_created": False,
    }
