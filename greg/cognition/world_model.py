"""Competing, versioned world models persisted on the canonical EventJournal.

Pure-stdlib cognitive module (``authority_created == False`` everywhere; zero
file I/O, network, subprocesses, wall-clock reads, ``eval``/``exec``/``sympify``,
or global mutable state). Persists strictly on :class:`greg.journal.Journal`
under three ``EVENT_TYPE_RE``-compliant event kinds:

- ``world_model.version`` (spine type ``greg.world_model.version``)
- ``world_model.contradiction`` (spine type ``greg.world_model.contradiction``)
- ``world_model.invalidated`` (spine type ``greg.world_model.invalidated``)

Reuses :mod:`greg.cognition.contracts` for canonical JSON/SHA-256 digests and
:mod:`greg.cognition.symbolic_law` for dimensional unit normalization and safe
monomial/unary formula checks. Internal consistency never implies empirical
truth or external verification.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import heapq
import json
import math
import re
from types import MappingProxyType
from typing import Any
import unicodedata

from events.spine import EventError, SENSITIVITY
from greg.cognition.contracts import CognitionError, canonical, digest
from greg.cognition.symbolic_law import parse_term, term_unit
from greg.journal import Journal, fact_id

SCHEMA_VERSION = "world-model/1"
VERSION_EVENT_KIND = "world_model.version"
CONTRADICTION_EVENT_KIND = "world_model.contradiction"
INVALIDATED_EVENT_KIND = "world_model.invalidated"
TRUTH_NOTE = (
    "internal consistency does not establish empirical truth or external verification"
)

MAX_FACTS = 256
MAX_EDGES = 1024
MAX_CONTRADICTIONS = 256
MAX_POSITIONS = 32
MAX_PROVENANCE_PER_FACT = 32
MAX_ASSUMPTIONS = 64
MAX_DISAGREEMENTS = 64
MAX_ID_CHARS = 128
MAX_TEXT_CHARS = 4000
MAX_UNIT_DIMS = 16

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*\Z")
FACT_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}\Z")
SYNTHETIC_SOURCE_PREFIX = "SYNTHETIC_CASE_STUDY"

_NON_ALNUM_RUN_RE = re.compile(r"[^a-z0-9]+")
_SYNTHETIC_TOKEN_RE = re.compile(r"[sc]yntheti[cs]_?[cs]a[cs]e_?[cs]tudy")
_FORMAT_SEP_CHARS = frozenset(("\u00a0", "\u180e", "\u00ad", "\u2060", "\u202e", "\u202c"))
_CONFUSABLE_DICT: dict[int, str] = {
    # Cyrillic lowercase lookalikes
    ord("\u0430"): "a",
    ord("\u0432"): "b",
    ord("\u0435"): "e",
    ord("\u043a"): "k",
    ord("\u043c"): "m",
    ord("\u043d"): "h",
    ord("\u043e"): "o",
    ord("\u0440"): "p",
    ord("\u0441"): "c",
    ord("\u0442"): "t",
    ord("\u0443"): "y",
    ord("\u0445"): "x",
    ord("\u0455"): "s",
    ord("\u0456"): "i",
    # Cyrillic uppercase lookalikes
    ord("\u0405"): "S",
    ord("\u0406"): "I",
    ord("\u0410"): "A",
    ord("\u0412"): "B",
    ord("\u0415"): "E",
    ord("\u041a"): "K",
    ord("\u041c"): "M",
    ord("\u041d"): "H",
    ord("\u041e"): "O",
    ord("\u0420"): "P",
    ord("\u0421"): "C",
    ord("\u0422"): "T",
    ord("\u0423"): "Y",
    ord("\u0425"): "X",
    # Greek uppercase/lowercase lookalikes & small-cap Y
    ord("\u0391"): "A",
    ord("\u0392"): "B",
    ord("\u0395"): "E",
    ord("\u0396"): "Z",
    ord("\u0397"): "H",
    ord("\u0399"): "I",
    ord("\u039a"): "K",
    ord("\u039c"): "M",
    ord("\u039d"): "N",
    ord("\u039f"): "O",
    ord("\u03a1"): "P",
    ord("\u03a4"): "T",
    ord("\u03a5"): "Y",
    ord("\u03a7"): "X",
    ord("\u03b1"): "a",
    ord("\u03b2"): "b",
    ord("\u03b5"): "e",
    ord("\u03b6"): "z",
    ord("\u03b7"): "h",
    ord("\u03b9"): "i",
    ord("\u03ba"): "k",
    ord("\u03bc"): "m",
    ord("\u03bd"): "v",
    ord("\u03bf"): "o",
    ord("\u03c1"): "p",
    ord("\u03c3"): "s",
    ord("\u03c4"): "t",
    ord("\u03c5"): "u",
    ord("\u03c7"): "x",
    ord("\u03f2"): "c",
    ord("\u03f9"): "c",
    ord("\u028f"): "y",
}
_CONFUSABLE_MAP = str.maketrans(_CONFUSABLE_DICT)
del _CONFUSABLE_DICT

_PROVENANCE_EXACT_KEYS = frozenset({
    "source_ref",
    "quote",
    "span_start",
    "span_end",
    "source_digest",
    "source_quality",
    "externally_verified",
    "verification_ref",
    "expires_at",
})
_INTERVAL_EXACT_KEYS = frozenset({"low", "high", "confidence", "method"})
_FACT_EXACT_KEYS = frozenset({
    "fact_key",
    "unit",
    "status",
    "value",
    "uncertainty_interval",
    "provenance",
    "unit_label",
    "required",
    "formula_term",
    "notes",
    "validity",
})
_EDGE_EXACT_KEYS = frozenset({"source", "target", "mechanism", "sign", "strength", "provenance"})
_POSITION_EXACT_KEYS = frozenset({
    "label",
    "value",
    "unit",
    "uncertainty_interval",
    "provenance",
    "source_version_id",
})
_CONTRADICTION_EXACT_KEYS = frozenset({
    "schema_version",
    "world_model_id",
    "version_id",
    "contradiction_id",
    "fact_keys",
    "kind",
    "description",
    "positions",
    "severity",
    "resolution_status",
    "resolution_note",
    "resolution_evidence_refs",
    "authority_created",
})
_INVALIDATION_EXACT_KEYS = frozenset({
    "schema_version",
    "world_model_id",
    "version_id",
    "parent_version_id",
    "changed_fact_key",
    "old_fact_digest",
    "new_fact_digest",
    "newly_invalidated_nodes",
    "invalidated_nodes",
    "unaffected_nodes",
    "reason",
    "authority_created",
})
_VERSION_EXACT_KEYS = frozenset({
    "schema_version",
    "world_model_id",
    "version_id",
    "parent_version_id",
    "framing_id",
    "assumptions",
    "disagreements_with",
    "facts",
    "causal_edges",
    "contradiction_ids",
    "contradictions_digest",
    "invalidated_nodes",
    "newly_invalidated_nodes",
    "changed_fact_key",
    "internal_consistency",
    "consistency_findings",
    "provenance_complete",
    "evidence_grounded",
    "has_synthetic_provenance",
    "externally_verified",
    "has_unresolved_missing",
    "model_status",
    "truth_note",
    "as_of",
    "version_digest",
    "authority_created",
})

_UNSET = object()


class WorldModelError(CognitionError):
    """Invalid world-model schema, provenance, fabrication attempt, or ambiguous fork."""


class MissingDataError(WorldModelError):
    """Required variable has no evidence-backed value/range or is invalidated."""


class UnitMismatchError(WorldModelError):
    """Incompatible dimensional units on a derived formula_term or fact update."""


class CausalCycleError(WorldModelError):
    """Causal edges contain a self-loop or directed cycle."""


class WorldModelIntegrityError(WorldModelError):
    """Journal replay digest, schema, or authority invariant check failed."""


class _StrEnum(str, Enum):
    def __str__(self) -> str:
        return self.value


class FactStatus(_StrEnum):
    SUPPORTED = "SUPPORTED"
    CONTESTED = "CONTESTED"
    MISSING_DATA = "MISSING_DATA"
    CONTRADICTED = "CONTRADICTED"
    UNRESOLVED_ABSTAIN = "UNRESOLVED_ABSTAIN"


class NodeValidity(_StrEnum):
    VALID = "VALID"
    UPDATED = "UPDATED"
    INVALIDATED = "INVALIDATED"


class SourceQuality(_StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"
    UNVERIFIED = "unverified"
    SYNTHETIC = "synthetic"


class ContradictionKind(_StrEnum):
    VALUE_CONFLICT = "VALUE_CONFLICT"
    UNIT_MISMATCH = "UNIT_MISMATCH"
    EVIDENCE_CONFLICT = "EVIDENCE_CONFLICT"
    CAUSAL_CONFLICT = "CAUSAL_CONFLICT"
    ASSUMPTION_CONFLICT = "ASSUMPTION_CONFLICT"


class ContradictionSeverity(_StrEnum):
    MINOR = "minor"
    MATERIAL = "material"
    CRITICAL = "critical"


class ResolutionStatus(_StrEnum):
    OPEN = "OPEN"
    RESOLVED_BY_EVIDENCE = "RESOLVED_BY_EVIDENCE"
    SUPERSEDED = "SUPERSEDED"


class EdgeSign(_StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    NONLINEAR = "nonlinear"
    UNKNOWN = "unknown"


_FACT_STATUS_VALUES = frozenset(m.value for m in FactStatus)
_NODE_VALIDITY_VALUES = frozenset(m.value for m in NodeValidity)
_SOURCE_QUALITY_VALUES = frozenset(m.value for m in SourceQuality)
_CONTRADICTION_KIND_VALUES = frozenset(m.value for m in ContradictionKind)
_CONTRADICTION_SEVERITY_VALUES = frozenset(m.value for m in ContradictionSeverity)
_RESOLUTION_STATUS_VALUES = frozenset(m.value for m in ResolutionStatus)
_EDGE_SIGN_VALUES = frozenset(m.value for m in EdgeSign)
_MODEL_STATUS_RANK = MappingProxyType({
    FactStatus.CONTRADICTED.value: 0,
    FactStatus.MISSING_DATA.value: 1,
    FactStatus.UNRESOLVED_ABSTAIN.value: 2,
    FactStatus.CONTESTED.value: 3,
    FactStatus.SUPPORTED.value: 4,
})


def _require_id(value: Any, label: str, *, exc: type[WorldModelError] = WorldModelError) -> str:
    if type(value) is not str or not value or len(value) > MAX_ID_CHARS or not ID_RE.fullmatch(value):
        raise exc(f"invalid {label}: must match {ID_RE.pattern} (1..{MAX_ID_CHARS} chars)")
    return value


def _require_fact_key(value: Any, label: str = "fact_key", *, exc: type[WorldModelError] = WorldModelError) -> str:
    if type(value) is not str or not value or len(value) > 64 or not FACT_KEY_RE.fullmatch(value):
        raise exc(f"invalid {label}: must match {FACT_KEY_RE.pattern} (1..64 chars)")
    return value


def _require_nonempty_str(
    value: Any,
    label: str,
    *,
    max_len: int = MAX_TEXT_CHARS,
    exc: type[WorldModelError] = WorldModelError,
) -> str:
    if type(value) is not str or not value.strip() or len(value) > max_len:
        raise exc(f"invalid {label}: non-empty string up to {max_len} chars required")
    return value


def _require_bounded_str(
    value: Any,
    label: str,
    *,
    max_len: int = MAX_TEXT_CHARS,
    exc: type[WorldModelError] = WorldModelError,
) -> str:
    if type(value) is not str or len(value) > max_len:
        raise exc(f"invalid {label}: string up to {max_len} chars required")
    return value


def _require_bool(value: Any, label: str, *, exc: type[WorldModelError] = WorldModelError) -> bool:
    if type(value) is not bool:
        raise exc(f"invalid {label}: strict bool required")
    return value


def _require_finite_float(
    value: Any,
    label: str,
    *,
    exc: type[WorldModelError] = WorldModelError,
) -> float:
    if type(value) not in (int, float):
        raise exc(f"invalid {label}: finite int or float required (bool rejected)")
    try:
        out = float(value)
    except OverflowError as err:
        raise exc(f"invalid {label}: numeric overflow") from err
    if not math.isfinite(out):
        raise exc(f"invalid {label}: NaN/Infinity rejected")
    return out


def _require_scalar_value(value: Any, label: str = "value", *, exc: type[WorldModelError] = WorldModelError) -> Any:
    if value is None or type(value) is bool:
        return value
    if type(value) is int:
        # Ensure strict JSON round-trip safety without rejecting normal ints.
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise exc(f"invalid {label}: NaN/Infinity rejected")
        return value
    if type(value) is str:
        return _require_nonempty_str(value, label, max_len=MAX_TEXT_CHARS, exc=exc)
    raise exc(f"invalid {label}: scalar int/float/str/bool/None required")


def _parse_iso_aware(value: Any, label: str, *, exc: type[WorldModelError] = WorldModelError) -> datetime:
    if type(value) is not str or not value or value.strip() != value or len(value) > 64:
        raise exc(f"invalid {label}: offset-aware ISO-8601 timestamp string required")
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as err:
        raise exc(f"invalid {label}: malformed ISO-8601 timestamp {value!r}") from err
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise exc(f"invalid {label}: timezone offset required on ISO-8601 timestamp {value!r}")
    return dt


def _is_synthetic_source_ref(source_ref: str) -> bool:
    nfkd = unicodedata.normalize("NFKD", source_ref)
    stripped = "".join(ch for ch in nfkd if unicodedata.category(ch) != "Mn")
    for repl in ("", " "):
        variant = "".join(
            repl if (unicodedata.category(ch) == "Cf" or ch in _FORMAT_SEP_CHARS) else ch
            for ch in stripped
        )
        folded = variant.translate(_CONFUSABLE_MAP).casefold().translate(_CONFUSABLE_MAP)
        normalized = _NON_ALNUM_RUN_RE.sub("_", folded).strip("_")
        if _SYNTHETIC_TOKEN_RE.search(normalized):
            return True
    return False


def normalize_unit(unit: Mapping[str, int]) -> dict[str, int]:
    """Normalize and validate a dimensional exponent map via ``symbolic_law.term_unit``."""
    if not isinstance(unit, Mapping):
        raise WorldModelError("unit must be an explicit Mapping[str, int] (None rejected)")
    if len(unit) > MAX_UNIT_DIMS:
        raise WorldModelError(f"too many unit dimensions: {len(unit)} > {MAX_UNIT_DIMS}")
    raw: dict[str, int] = {}
    for k, v in unit.items():
        if type(k) is not str or not k or k.strip() != k or len(k) > 64:
            raise WorldModelError(f"invalid unit dimension key: {k!r}")
        if type(v) is not int:
            raise WorldModelError(f"invalid unit exponent for {k!r}: strict int required (bool rejected)")
        raw[k] = v
    try:
        normalized = term_unit({"op": "monomial", "powers": {"__u__": 1}}, {"__u__": raw})
    except ValueError as err:
        raise WorldModelError(f"invalid unit map: {err}") from err
    if normalized is None:
        raise WorldModelError("unit normalization failed unexpectedly")
    if len(normalized) > MAX_UNIT_DIMS:
        raise WorldModelError(f"too many unit dimensions: {len(normalized)} > {MAX_UNIT_DIMS}")
    return normalized


def _normalize_unit_tuple(unit: Any, *, exc: type[WorldModelError] = WorldModelError) -> tuple[tuple[str, int], ...]:
    if isinstance(unit, Mapping):
        mapping = unit
    elif isinstance(unit, tuple):
        if len(unit) > MAX_UNIT_DIMS:
            raise exc(f"too many unit dimensions: {len(unit)} > {MAX_UNIT_DIMS}")
        mapping = {}
        for item in unit:
            if not isinstance(item, tuple) or len(item) != 2:
                raise exc(f"invalid unit pair: {item!r}")
            k, v = item
            if type(k) is not str:
                raise exc(f"invalid unit dimension key: {k!r}")
            if k in mapping:
                raise exc(f"duplicate unit dimension key: {k!r}")
            mapping[k] = v
    else:
        raise exc("unit must be an explicit Mapping[str, int] or tuple of (dim, exp) pairs")
    try:
        norm = normalize_unit(mapping)
    except WorldModelError as err:
        if exc is WorldModelError:
            raise
        raise exc(str(err)) from err
    return tuple(sorted(norm.items()))


def _materialize_secrets(private_secrets: Iterable[str]) -> tuple[str, ...]:
    if isinstance(private_secrets, (str, bytes, bytearray)) or not isinstance(private_secrets, Iterable):
        raise WorldModelError("private_secrets must be an iterable of secret strings, not a bare string")
    out: list[str] = []
    for s in private_secrets:
        if type(s) is not str:
            raise WorldModelError("private_secrets entries must be exact str")
        if s:
            out.append(s)
    return tuple(out)


def _guard_private_secrets(payload: Any, private_secrets: Iterable[str], *, context: str) -> None:
    secrets = _materialize_secrets(private_secrets)
    if not secrets:
        return
    # Lazy import only when caller supplies non-empty secrets (2A-Sealed-Tripwire).
    from greg.cognition.epistemic_tom import assert_no_private_leak

    assert_no_private_leak(payload, secrets, context=context)


def _check_value_against_interval(
    value: Any,
    interval: UncertaintyInterval | None,
    unit_tuple: tuple[tuple[str, int], ...],
    *,
    exc: type[WorldModelError] = WorldModelError,
) -> None:
    if isinstance(value, (str, bool)):
        if unit_tuple:
            raise exc("non-numeric str/bool value must be dimensionless (unit={})")
        if interval is not None:
            raise exc("non-numeric str/bool value cannot carry an uncertainty_interval")
        return
    if type(value) in (int, float) and interval is not None:
        try:
            in_bounds = interval.low <= value <= interval.high
        except OverflowError as err:
            raise exc("numeric value overflows float comparison against uncertainty_interval") from err
        if not in_bounds:
            raise exc(
                f"value {value!r} lies outside uncertainty_interval [{interval.low}, {interval.high}]"
            )


def _validate_enum(value: Any, allowed: frozenset[str], label: str, *, exc: type[WorldModelError] = WorldModelError) -> str:
    if isinstance(value, Enum):
        value = value.value
    if type(value) is not str or value not in allowed:
        raise exc(f"invalid {label}: {value!r} not in {sorted(allowed)}")
    return value


def _validate_provenance_tuple(
    provenance: Any,
    *,
    label: str = "provenance",
    exc: type[WorldModelError] = WorldModelError,
) -> tuple[ProvenanceRef, ...]:
    if not isinstance(provenance, tuple):
        raise exc(f"{label} must be a tuple of ProvenanceRef")
    if len(provenance) > MAX_PROVENANCE_PER_FACT:
        raise exc(f"{label} length {len(provenance)} exceeds MAX_PROVENANCE_PER_FACT={MAX_PROVENANCE_PER_FACT}")
    for item in provenance:
        if not isinstance(item, ProvenanceRef):
            raise exc(f"{label} items must be ProvenanceRef instances")
    return provenance


def _check_json_finite(value: Any, *, exc: type[WorldModelError] = WorldModelError) -> None:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as err:
        raise exc(f"payload is not strict finite JSON: {err}") from err


@dataclass(frozen=True)
class ProvenanceRef:
    """Immutable citation/audit anchor for a fact or contradiction position."""

    source_ref: str
    quote: str
    span_start: int | None = None
    span_end: int | None = None
    source_digest: str | None = None
    source_quality: str = SourceQuality.UNVERIFIED.value
    externally_verified: bool = False
    verification_ref: str | None = None
    expires_at: str | None = None

    def __post_init__(self) -> None:
        source_ref = _require_nonempty_str(self.source_ref, "source_ref", max_len=512)
        if source_ref.strip() != source_ref:
            raise WorldModelError("source_ref must not have leading or trailing whitespace")
        quote = _require_nonempty_str(self.quote, "quote", max_len=MAX_TEXT_CHARS)
        sq = _validate_enum(self.source_quality, _SOURCE_QUALITY_VALUES, "source_quality")

        # Bi-directional SYNTHETIC_CASE_STUDY <-> source_quality="synthetic" enforcement.
        is_syn = _is_synthetic_source_ref(source_ref)
        if is_syn and sq != SourceQuality.SYNTHETIC.value:
            raise WorldModelError(
                f"source_ref {source_ref!r} referencing {SYNTHETIC_SOURCE_PREFIX} must use source_quality='synthetic'"
            )
        if sq == SourceQuality.SYNTHETIC.value and not is_syn:
            raise WorldModelError(
                f"source_quality='synthetic' requires source_ref referencing '{SYNTHETIC_SOURCE_PREFIX}'"
            )

        if (self.span_start is None) != (self.span_end is None):
            raise WorldModelError("span_start and span_end must both be set or both be None")
        if self.span_start is not None:
            if type(self.span_start) is not int or type(self.span_end) is not int:
                raise WorldModelError("span_start and span_end must be strict ints (bool rejected)")
            if self.span_start < 0 or self.span_end <= self.span_start:
                raise WorldModelError("invalid span bounds: require 0 <= span_start < span_end")
            if self.span_end - self.span_start != len(quote):
                raise WorldModelError(
                    f"span length {self.span_end - self.span_start} != len(quote) {len(quote)}"
                )

        if self.source_digest is not None:
            if type(self.source_digest) is not str or not DIGEST_RE.fullmatch(self.source_digest):
                raise WorldModelError("source_digest must match sha256:<64 lowercase hex>")

        ev = _require_bool(self.externally_verified, "externally_verified")
        ver_ref = self.verification_ref
        if ver_ref is not None:
            ver_ref = _require_nonempty_str(ver_ref, "verification_ref", max_len=512)
        if ev:
            if sq != SourceQuality.PRIMARY.value:
                raise WorldModelError(
                    f"externally_verified=True requires source_quality='primary', got {sq!r}"
                )
            if not ver_ref:
                raise WorldModelError("externally_verified=True requires non-empty verification_ref")

        if self.expires_at is not None:
            _parse_iso_aware(self.expires_at, "expires_at")

        object.__setattr__(self, "source_quality", sq)
        object.__setattr__(self, "externally_verified", ev)
        object.__setattr__(self, "verification_ref", ver_ref)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_ref": self.source_ref,
            "quote": self.quote,
            "span_start": self.span_start,
            "span_end": self.span_end,
            "source_digest": self.source_digest,
            "source_quality": self.source_quality,
            "externally_verified": self.externally_verified,
            "verification_ref": self.verification_ref,
            "expires_at": self.expires_at,
        }


@dataclass(frozen=True)
class UncertaintyInterval:
    """Immutable finite numeric interval ``[low, high]``."""

    low: float
    high: float
    confidence: float | None = None
    method: str | None = None

    def __post_init__(self) -> None:
        low = _require_finite_float(self.low, "low")
        high = _require_finite_float(self.high, "high")
        if low > high:
            raise WorldModelError(f"invalid UncertaintyInterval: low ({low}) > high ({high})")
        conf = self.confidence
        if conf is not None:
            conf = _require_finite_float(conf, "confidence")
            if not (0.0 < conf <= 1.0):
                raise WorldModelError(f"invalid confidence {conf}: require 0.0 < confidence <= 1.0")
        method = self.method
        if method is not None:
            method = _require_nonempty_str(method, "method", max_len=128)
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "high", high)
        object.__setattr__(self, "confidence", conf)
        object.__setattr__(self, "method", method)

    def to_dict(self) -> dict[str, Any]:
        return {
            "low": self.low,
            "high": self.high,
            "confidence": self.confidence,
            "method": self.method,
        }


@dataclass(frozen=True)
class WorldFact:
    """Immutable governed fact node inside a :class:`WorldModelVersion`."""

    fact_key: str
    unit: tuple[tuple[str, int], ...]
    status: str
    value: int | float | str | bool | None = None
    uncertainty_interval: UncertaintyInterval | None = None
    provenance: tuple[ProvenanceRef, ...] = ()
    unit_label: str | None = None
    required: bool = True
    formula_term: str | None = None
    notes: str = ""
    validity: str = NodeValidity.VALID.value

    def __post_init__(self) -> None:
        self._validate(allow_invalidated=False)

    def _validate(self, *, allow_invalidated: bool, exc: type[WorldModelError] = WorldModelError) -> None:
        _require_fact_key(self.fact_key, "fact_key", exc=exc)
        unit_tuple = _normalize_unit_tuple(self.unit, exc=exc)
        status = _validate_enum(self.status, _FACT_STATUS_VALUES, "status", exc=exc)
        value = _require_scalar_value(self.value, "value", exc=exc)
        interval = self.uncertainty_interval
        if interval is not None and not isinstance(interval, UncertaintyInterval):
            raise exc("uncertainty_interval must be UncertaintyInterval or None")
        _check_value_against_interval(value, interval, unit_tuple, exc=exc)
        prov = _validate_provenance_tuple(self.provenance, label="provenance", exc=exc)

        unit_label = self.unit_label
        if unit_label is not None:
            unit_label = _require_nonempty_str(unit_label, "unit_label", max_len=64, exc=exc)
        req = _require_bool(self.required, "required", exc=exc)
        formula = self.formula_term
        if formula is not None:
            formula = _require_nonempty_str(formula, "formula_term", max_len=128, exc=exc)
        notes = _require_bounded_str(self.notes, "notes", max_len=MAX_TEXT_CHARS, exc=exc)
        validity = _validate_enum(self.validity, _NODE_VALIDITY_VALUES, "validity", exc=exc)
        if not allow_invalidated and validity == NodeValidity.INVALIDATED.value:
            raise exc("caller cannot construct WorldFact directly with validity='INVALIDATED'")

        # Zero-fabrication invariant matrix.
        has_payload = value is not None or interval is not None
        if status == FactStatus.MISSING_DATA.value:
            if has_payload:
                raise exc("MISSING_DATA fact must have value=None and uncertainty_interval=None")
        elif status in (
            FactStatus.SUPPORTED.value,
            FactStatus.CONTESTED.value,
            FactStatus.CONTRADICTED.value,
        ):
            if not has_payload:
                raise exc(f"{status} fact requires value or uncertainty_interval")
            if not prov:
                raise exc(f"{status} fact requires at least one ProvenanceRef")
        elif status == FactStatus.UNRESOLVED_ABSTAIN.value:
            if has_payload and not prov:
                raise exc("UNRESOLVED_ABSTAIN fact carrying value or interval requires ProvenanceRef")

        object.__setattr__(self, "unit", unit_tuple)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "unit_label", unit_label)
        object.__setattr__(self, "required", req)
        object.__setattr__(self, "formula_term", formula)
        object.__setattr__(self, "notes", notes)
        object.__setattr__(self, "validity", validity)

    @property
    def unit_dict(self) -> dict[str, int]:
        return dict(self.unit)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_key": self.fact_key,
            "unit": self.unit_dict,
            "status": self.status,
            "value": self.value,
            "uncertainty_interval": (
                self.uncertainty_interval.to_dict() if self.uncertainty_interval is not None else None
            ),
            "provenance": [p.to_dict() for p in self.provenance],
            "unit_label": self.unit_label,
            "required": self.required,
            "formula_term": self.formula_term,
            "notes": self.notes,
            "validity": self.validity,
        }


def _clone_fact_with_validity(fact: WorldFact, validity: str) -> WorldFact:
    validated_validity = _validate_enum(validity, _NODE_VALIDITY_VALUES, "validity")
    obj = object.__new__(WorldFact)
    object.__setattr__(obj, "fact_key", fact.fact_key)
    object.__setattr__(obj, "unit", fact.unit)
    object.__setattr__(obj, "status", fact.status)
    object.__setattr__(obj, "value", fact.value)
    object.__setattr__(obj, "uncertainty_interval", fact.uncertainty_interval)
    object.__setattr__(obj, "provenance", fact.provenance)
    object.__setattr__(obj, "unit_label", fact.unit_label)
    object.__setattr__(obj, "required", fact.required)
    object.__setattr__(obj, "formula_term", fact.formula_term)
    object.__setattr__(obj, "notes", fact.notes)
    object.__setattr__(obj, "validity", validated_validity)
    return obj


def _fact_semantic_dict(fact: WorldFact) -> dict[str, Any]:
    data = fact.to_dict()
    data.pop("validity", None)
    return data


@dataclass(frozen=True)
class CausalEdge:
    """Directed causal/dependency link between two facts in a world model."""

    source: str
    target: str
    mechanism: str
    sign: str = EdgeSign.UNKNOWN.value
    strength: str | None = None
    provenance: tuple[ProvenanceRef, ...] = ()

    def __post_init__(self) -> None:
        _require_fact_key(self.source, "source")
        _require_fact_key(self.target, "target")
        if self.source == self.target:
            raise CausalCycleError(f"self-loop causal edge prohibited: {self.source} -> {self.target}")
        mechanism = _require_nonempty_str(self.mechanism, "mechanism", max_len=256)
        sign = _validate_enum(self.sign, _EDGE_SIGN_VALUES, "sign")
        strength = self.strength
        if strength is not None:
            strength = _require_nonempty_str(strength, "strength", max_len=128)
        prov = _validate_provenance_tuple(self.provenance, label="edge.provenance")
        object.__setattr__(self, "mechanism", mechanism)
        object.__setattr__(self, "sign", sign)
        object.__setattr__(self, "strength", strength)
        object.__setattr__(self, "provenance", prov)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "mechanism": self.mechanism,
            "sign": self.sign,
            "strength": self.strength,
            "provenance": [p.to_dict() for p in self.provenance],
        }


@dataclass(frozen=True)
class ContradictionPosition:
    """One preserved competing claim inside a :class:`ContradictionRecord`."""

    label: str
    value: int | float | str | bool | None
    unit: tuple[tuple[str, int], ...]
    uncertainty_interval: UncertaintyInterval | None = None
    provenance: tuple[ProvenanceRef, ...] = ()
    source_version_id: str | None = None

    def __post_init__(self) -> None:
        label = _require_nonempty_str(self.label, "position.label", max_len=128)
        value = _require_scalar_value(self.value, "position.value")
        unit_tuple = _normalize_unit_tuple(self.unit)
        interval = self.uncertainty_interval
        if interval is not None and not isinstance(interval, UncertaintyInterval):
            raise WorldModelError("position.uncertainty_interval must be UncertaintyInterval or None")
        _check_value_against_interval(value, interval, unit_tuple)
        prov = _validate_provenance_tuple(self.provenance, label="position.provenance")
        src_vid = self.source_version_id
        if src_vid is not None:
            src_vid = _require_id(src_vid, "position.source_version_id")
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "unit", unit_tuple)
        object.__setattr__(self, "source_version_id", src_vid)
        object.__setattr__(self, "provenance", prov)

    @property
    def unit_dict(self) -> dict[str, int]:
        return dict(self.unit)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "value": self.value,
            "unit": self.unit_dict,
            "uncertainty_interval": (
                self.uncertainty_interval.to_dict() if self.uncertainty_interval is not None else None
            ),
            "provenance": [p.to_dict() for p in self.provenance],
            "source_version_id": self.source_version_id,
        }


@dataclass(frozen=True)
class ContradictionRecord:
    """Explicit unresolved or resolved conflict preserving >= 2 competing positions."""

    contradiction_id: str
    fact_keys: tuple[str, ...]
    kind: str
    description: str
    positions: tuple[ContradictionPosition, ...]
    severity: str = ContradictionSeverity.MATERIAL.value
    resolution_status: str = ResolutionStatus.OPEN.value
    resolution_note: str | None = None
    resolution_evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_id(self.contradiction_id, "contradiction_id")
        if not isinstance(self.fact_keys, tuple) or not self.fact_keys:
            raise WorldModelError("contradiction.fact_keys must be a non-empty tuple of fact keys")
        keys_checked = tuple(sorted({_require_fact_key(k, "contradiction.fact_key") for k in self.fact_keys}))
        if len(keys_checked) != len(self.fact_keys):
            raise WorldModelError("contradiction.fact_keys contains duplicate keys")
        kind = _validate_enum(self.kind, _CONTRADICTION_KIND_VALUES, "contradiction.kind")
        desc = _require_nonempty_str(self.description, "contradiction.description", max_len=MAX_TEXT_CHARS)
        if not isinstance(self.positions, tuple):
            raise WorldModelError("contradiction.positions must be a tuple of ContradictionPosition")
        if len(self.positions) < 2 or len(self.positions) > MAX_POSITIONS:
            raise WorldModelError(
                f"contradiction requires 2..{MAX_POSITIONS} competing positions (got {len(self.positions)})"
            )
        for pos in self.positions:
            if not isinstance(pos, ContradictionPosition):
                raise WorldModelError("contradiction.positions items must be ContradictionPosition instances")
        severity = _validate_enum(self.severity, _CONTRADICTION_SEVERITY_VALUES, "contradiction.severity")
        res_status = _validate_enum(self.resolution_status, _RESOLUTION_STATUS_VALUES, "resolution_status")

        res_note = self.resolution_note
        if res_note is not None:
            res_note = _require_nonempty_str(res_note, "resolution_note", max_len=MAX_TEXT_CHARS)
        if not isinstance(self.resolution_evidence_refs, tuple):
            raise WorldModelError("resolution_evidence_refs must be a tuple of non-empty strings")
        ev_refs = tuple(
            _require_nonempty_str(r, "resolution_evidence_ref", max_len=512)
            for r in self.resolution_evidence_refs
        )
        if len(ev_refs) > MAX_PROVENANCE_PER_FACT:
            raise WorldModelError("too many resolution_evidence_refs")

        if res_status != ResolutionStatus.OPEN.value and not res_note:
            raise WorldModelError(f"resolution_status={res_status!r} requires non-empty resolution_note")
        if res_status == ResolutionStatus.RESOLVED_BY_EVIDENCE.value and not ev_refs:
            raise WorldModelError("RESOLVED_BY_EVIDENCE requires non-empty resolution_evidence_refs")

        object.__setattr__(self, "fact_keys", keys_checked)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "description", desc)
        object.__setattr__(self, "severity", severity)
        object.__setattr__(self, "resolution_status", res_status)
        object.__setattr__(self, "resolution_note", res_note)
        object.__setattr__(self, "resolution_evidence_refs", ev_refs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contradiction_id": self.contradiction_id,
            "fact_keys": list(self.fact_keys),
            "kind": self.kind,
            "description": self.description,
            "positions": [p.to_dict() for p in self.positions],
            "severity": self.severity,
            "resolution_status": self.resolution_status,
            "resolution_note": self.resolution_note,
            "resolution_evidence_refs": list(self.resolution_evidence_refs),
        }


@dataclass(frozen=True)
class InvalidationRecord:
    """Immutable record of downstream invalidations emitted by ``apply_fact_change``."""

    schema_version: str
    world_model_id: str
    version_id: str
    parent_version_id: str
    changed_fact_key: str
    old_fact_digest: str | None
    new_fact_digest: str
    newly_invalidated_nodes: tuple[str, ...]
    invalidated_nodes: tuple[str, ...]
    unaffected_nodes: tuple[str, ...]
    reason: str
    event_id: str | None = None
    authority_created: bool = False

    def __post_init__(self) -> None:
        if type(self.schema_version) is not str or self.schema_version != SCHEMA_VERSION:
            raise WorldModelIntegrityError(f"unexpected invalidation schema_version: {self.schema_version!r}")
        _require_id(self.world_model_id, "world_model_id", exc=WorldModelIntegrityError)
        _require_id(self.version_id, "version_id", exc=WorldModelIntegrityError)
        _require_id(self.parent_version_id, "parent_version_id", exc=WorldModelIntegrityError)
        _require_fact_key(self.changed_fact_key, "changed_fact_key", exc=WorldModelIntegrityError)
        if self.old_fact_digest is not None and (
            type(self.old_fact_digest) is not str or not DIGEST_RE.fullmatch(self.old_fact_digest)
        ):
            raise WorldModelIntegrityError("invalid old_fact_digest")
        if type(self.new_fact_digest) is not str or not DIGEST_RE.fullmatch(self.new_fact_digest):
            raise WorldModelIntegrityError("invalid new_fact_digest")
        _require_nonempty_str(self.reason, "reason", max_len=MAX_TEXT_CHARS, exc=WorldModelIntegrityError)
        if self.authority_created is not False:
            raise WorldModelIntegrityError("authority_created must be strictly False")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "world_model_id": self.world_model_id,
            "version_id": self.version_id,
            "parent_version_id": self.parent_version_id,
            "changed_fact_key": self.changed_fact_key,
            "old_fact_digest": self.old_fact_digest,
            "new_fact_digest": self.new_fact_digest,
            "newly_invalidated_nodes": list(self.newly_invalidated_nodes),
            "invalidated_nodes": list(self.invalidated_nodes),
            "unaffected_nodes": list(self.unaffected_nodes),
            "reason": self.reason,
            "event_id": self.event_id,
            "authority_created": False,
        }


@dataclass(frozen=True)
class WorldModelVersion:
    """Immutable snapshot of one world-model framing/version."""

    schema_version: str
    world_model_id: str
    version_id: str
    parent_version_id: str | None
    framing_id: str
    assumptions: tuple[str, ...]
    disagreements_with: tuple[str, ...]
    facts: tuple[WorldFact, ...]
    causal_edges: tuple[CausalEdge, ...]
    contradictions: tuple[ContradictionRecord, ...]
    invalidated_nodes: tuple[str, ...]
    newly_invalidated_nodes: tuple[str, ...]
    changed_fact_key: str | None
    internal_consistency: bool
    consistency_findings: tuple[str, ...]
    provenance_complete: bool
    evidence_grounded: bool
    has_synthetic_provenance: bool
    externally_verified: bool
    has_unresolved_missing: bool
    model_status: str
    truth_note: str
    as_of: str | None
    version_digest: str
    event_id: str | None = None
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.authority_created is not False:
            raise WorldModelIntegrityError("authority_created must be strictly False")
        if self.parent_version_id is not None and self.version_id == self.parent_version_id:
            raise WorldModelError("version cannot be its own parent")
        if self.version_id in self.disagreements_with:
            raise WorldModelError("version cannot list itself in disagreements_with")

    @property
    def fact_map(self) -> MappingProxyType[str, WorldFact]:
        return MappingProxyType({f.fact_key: f for f in self.facts})

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "world_model_id": self.world_model_id,
            "version_id": self.version_id,
            "parent_version_id": self.parent_version_id,
            "framing_id": self.framing_id,
            "assumptions": list(self.assumptions),
            "disagreements_with": list(self.disagreements_with),
            "facts": [f.to_dict() for f in self.facts],
            "causal_edges": [e.to_dict() for e in self.causal_edges],
            "contradictions": [c.to_dict() for c in self.contradictions],
            "invalidated_nodes": list(self.invalidated_nodes),
            "newly_invalidated_nodes": list(self.newly_invalidated_nodes),
            "changed_fact_key": self.changed_fact_key,
            "internal_consistency": self.internal_consistency,
            "consistency_findings": list(self.consistency_findings),
            "provenance_complete": self.provenance_complete,
            "evidence_grounded": self.evidence_grounded,
            "has_synthetic_provenance": self.has_synthetic_provenance,
            "externally_verified": self.externally_verified,
            "has_unresolved_missing": self.has_unresolved_missing,
            "model_status": self.model_status,
            "truth_note": self.truth_note,
            "as_of": self.as_of,
            "version_digest": self.version_digest,
            "event_id": self.event_id,
            "authority_created": False,
        }


@dataclass(frozen=True)
class WorldModelHistory:
    """Immutable deterministic reconstruction of one world model from ``Journal``."""

    world_model_id: str
    versions: tuple[WorldModelVersion, ...]
    roots: tuple[str, ...]
    heads: tuple[str, ...]
    children: MappingProxyType[str, tuple[str, ...]]
    contradictions_by_version: MappingProxyType[str, tuple[ContradictionRecord, ...]]
    invalidations_by_version: MappingProxyType[str, tuple[InvalidationRecord, ...]]
    incomplete_versions: tuple[str, ...]
    ignored_spoofed_events: int
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.authority_created is not False:
            raise WorldModelIntegrityError("authority_created must be strictly False")

    @property
    def by_id(self) -> MappingProxyType[str, WorldModelVersion]:
        return MappingProxyType({v.version_id: v for v in self.versions})


def make_fact(
    fact_key: str,
    *,
    unit: Mapping[str, int],
    status: str,
    value: int | float | str | bool | None = None,
    uncertainty_interval: UncertaintyInterval | None = None,
    provenance: Iterable[ProvenanceRef] = (),
    unit_label: str | None = None,
    required: bool = True,
    formula_term: str | None = None,
    notes: str = "",
) -> WorldFact:
    """Construct a validated immutable :class:`WorldFact` (explicit ``unit`` required)."""
    if unit is None:
        raise WorldModelError("unit is mandatory (pass {} for dimensionless facts)")
    if isinstance(provenance, (str, bytes)):
        raise WorldModelError("provenance must be an iterable of ProvenanceRef, not a string")
    return WorldFact(
        fact_key=fact_key,
        unit=_normalize_unit_tuple(unit),
        status=status,
        value=value,
        uncertainty_interval=uncertainty_interval,
        provenance=tuple(provenance),
        unit_label=unit_label,
        required=required,
        formula_term=formula_term,
        notes=notes,
        validity=NodeValidity.VALID.value,
    )


def make_contradiction(
    *,
    fact_keys: Iterable[str],
    kind: str,
    description: str,
    positions: Iterable[ContradictionPosition],
    contradiction_id: str | None = None,
    severity: str = ContradictionSeverity.MATERIAL.value,
    resolution_status: str = ResolutionStatus.OPEN.value,
    resolution_note: str | None = None,
    resolution_evidence_refs: Iterable[str] = (),
) -> ContradictionRecord:
    """Construct a validated :class:`ContradictionRecord` with deterministic ID if omitted."""
    if isinstance(fact_keys, (str, bytes)):
        raise WorldModelError("fact_keys must be an iterable of fact key strings, not a bare string")
    if isinstance(resolution_evidence_refs, (str, bytes)):
        raise WorldModelError("resolution_evidence_refs must be an iterable of strings, not a bare string")
    raw_keys = list(fact_keys)
    keys_sorted = tuple(sorted({_require_fact_key(k, "contradiction.fact_key") for k in raw_keys}))
    if len(keys_sorted) != len(raw_keys):
        raise WorldModelError("contradiction.fact_keys contains duplicate keys")
    pos_tuple = tuple(positions)
    ev_refs = tuple(resolution_evidence_refs)
    kind_val = _validate_enum(kind, _CONTRADICTION_KIND_VALUES, "contradiction.kind")
    sev_val = _validate_enum(severity, _CONTRADICTION_SEVERITY_VALUES, "contradiction.severity")
    res_val = _validate_enum(resolution_status, _RESOLUTION_STATUS_VALUES, "resolution_status")

    if contradiction_id is None:
        semantic_body = {
            "fact_keys": list(keys_sorted),
            "kind": kind_val,
            "description": description,
            "positions": [p.to_dict() if isinstance(p, ContradictionPosition) else None for p in pos_tuple],
            "severity": sev_val,
        }
        _check_json_finite(semantic_body)
        ctr_id = f"ctr-{digest(semantic_body)[7:19]}"
    else:
        ctr_id = contradiction_id

    return ContradictionRecord(
        contradiction_id=ctr_id,
        fact_keys=keys_sorted,
        kind=kind_val,
        description=description,
        positions=pos_tuple,
        severity=sev_val,
        resolution_status=res_val,
        resolution_note=resolution_note,
        resolution_evidence_refs=ev_refs,
    )


def resolve_contradiction(
    record: ContradictionRecord,
    *,
    resolution_status: str,
    resolution_note: str,
    resolution_evidence_refs: Iterable[str] = (),
) -> ContradictionRecord:
    """Return a new frozen resolved :class:`ContradictionRecord` (original untouched)."""
    if not isinstance(record, ContradictionRecord):
        raise WorldModelError("record must be a ContradictionRecord")
    if isinstance(resolution_evidence_refs, (str, bytes)):
        raise WorldModelError("resolution_evidence_refs must be an iterable of strings, not a bare string")
    status = _validate_enum(resolution_status, _RESOLUTION_STATUS_VALUES, "resolution_status")
    if status == ResolutionStatus.OPEN.value:
        raise WorldModelError("resolve_contradiction requires a non-OPEN resolution_status")
    return ContradictionRecord(
        contradiction_id=record.contradiction_id,
        fact_keys=record.fact_keys,
        kind=record.kind,
        description=record.description,
        positions=record.positions,
        severity=record.severity,
        resolution_status=status,
        resolution_note=resolution_note,
        resolution_evidence_refs=tuple(resolution_evidence_refs),
    )


def validate_dag(fact_keys: Iterable[str], causal_edges: Iterable[CausalEdge]) -> tuple[str, ...]:
    """Iterative Kahn topological sort with ``heapq`` tie-breaking (no recursion)."""
    if isinstance(fact_keys, (str, bytes)):
        raise WorldModelError("fact_keys must be an iterable of fact key strings")
    keys: set[str] = set()
    for k in fact_keys:
        keys.add(_require_fact_key(k, "fact_key"))

    adj: dict[str, list[str]] = {k: [] for k in keys}
    indegree: dict[str, int] = {k: 0 for k in keys}
    seen_triples: set[tuple[str, str, str]] = set()

    for edge in causal_edges:
        if not isinstance(edge, CausalEdge):
            raise WorldModelError("causal_edges items must be CausalEdge instances")
        if edge.source == edge.target:
            raise CausalCycleError(f"self-loop causal edge prohibited: {edge.source} -> {edge.target}")
        if edge.source not in keys or edge.target not in keys:
            raise WorldModelError(
                f"dangling causal edge endpoint: {edge.source!r} -> {edge.target!r}"
            )
        triple = (edge.source, edge.target, edge.mechanism)
        if triple in seen_triples:
            raise WorldModelError(f"duplicate causal edge: {triple!r}")
        seen_triples.add(triple)
        adj[edge.source].append(edge.target)
        indegree[edge.target] += 1

    heap: list[str] = [k for k, deg in indegree.items() if deg == 0]
    heapq.heapify(heap)
    order: list[str] = []

    while heap:
        node = heapq.heappop(heap)
        order.append(node)
        for nxt in adj[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(heap, nxt)

    if len(order) != len(keys):
        cycle_nodes = sorted(k for k, deg in indegree.items() if deg > 0)
        raise CausalCycleError(f"causal DAG contains a cycle involving nodes: {cycle_nodes}")
    return tuple(order)


def downstream_closure(causal_edges: Iterable[CausalEdge], root_key: str) -> tuple[str, ...]:
    """Iterative BFS returning sorted strictly downstream node keys (path length >= 1)."""
    _require_fact_key(root_key, "root_key")
    adj: dict[str, list[str]] = {}
    for edge in causal_edges:
        if not isinstance(edge, CausalEdge):
            raise WorldModelError("causal_edges items must be CausalEdge instances")
        adj.setdefault(edge.source, []).append(edge.target)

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


def _ref_fresh(ref: ProvenanceRef, as_of_dt: datetime | None) -> bool:
    if as_of_dt is None or ref.expires_at is None:
        return True
    return _parse_iso_aware(ref.expires_at, "expires_at") > as_of_dt


def _evaluate_model_metrics(
    *,
    facts: tuple[WorldFact, ...],
    edges: tuple[CausalEdge, ...],
    contradictions: tuple[ContradictionRecord, ...],
    invalidated_nodes: tuple[str, ...],
    strict_units: bool,
    as_of: str | None,
) -> dict[str, Any]:
    as_of_dt = _parse_iso_aware(as_of, "as_of") if as_of is not None else None
    fact_map = {f.fact_key: f for f in facts}
    formula_findings: list[str] = []
    blocking_formula_findings: list[str] = []

    for fact in facts:
        if fact.formula_term is None:
            continue
        upstream = tuple(sorted({e.source for e in edges if e.target == fact.fact_key}))
        ast = parse_term(fact.formula_term, upstream)
        finding: str | None = None
        if ast is None:
            finding = (
                f"FORMULA_INVALID:{fact.fact_key}:{fact.formula_term}"
                " (symbolic_law.parse_term requires alphabetically sorted factor names"
                " referencing upstream edges, with no '+'/'-' sums)"
            )
        else:
            expected_u = term_unit(ast, {k: fact_map[k].unit_dict for k in upstream})
            if expected_u is None:
                finding = f"UNIT_INVALID_UNARY:{fact.fact_key}:{fact.formula_term}"
            elif expected_u != fact.unit_dict:
                finding = (
                    f"UNIT_MISMATCH:{fact.fact_key}:expected={canonical(expected_u)}"
                    f":declared={canonical(fact.unit_dict)}"
                )
        if finding is not None:
            formula_findings.append(finding)
            if fact.validity != NodeValidity.INVALIDATED.value:
                blocking_formula_findings.append(finding)

    if strict_units and blocking_formula_findings:
        raise UnitMismatchError("; ".join(blocking_formula_findings))

    open_material_or_critical = [
        c
        for c in contradictions
        if c.resolution_status == ResolutionStatus.OPEN.value
        and c.severity in (ContradictionSeverity.MATERIAL.value, ContradictionSeverity.CRITICAL.value)
    ]
    open_minor = [
        c
        for c in contradictions
        if c.resolution_status == ResolutionStatus.OPEN.value
        and c.severity == ContradictionSeverity.MINOR.value
    ]

    consistency_findings = tuple(
        formula_findings + [f"OPEN_CONTRADICTION:{c.contradiction_id}" for c in open_material_or_critical]
    )
    internal_consistency = len(consistency_findings) == 0

    provenance_complete = all(
        len(f.provenance) >= 1
        for f in facts
        if f.value is not None or f.uncertainty_interval is not None
    )
    has_synthetic_provenance = any(
        p.source_quality == SourceQuality.SYNTHETIC.value
        for f in facts
        for p in f.provenance
    )
    required_facts = [f for f in facts if f.required]
    has_unresolved_missing = any(
        f.status in (FactStatus.MISSING_DATA.value, FactStatus.UNRESOLVED_ABSTAIN.value)
        or (f.value is None and f.uncertainty_interval is None)
        for f in required_facts
    )

    if not facts:
        model_status = FactStatus.MISSING_DATA.value
    elif open_material_or_critical or any(f.status == FactStatus.CONTRADICTED.value for f in facts):
        model_status = FactStatus.CONTRADICTED.value
    elif has_unresolved_missing and any(
        f.status == FactStatus.MISSING_DATA.value or (f.value is None and f.uncertainty_interval is None)
        for f in required_facts
    ):
        model_status = FactStatus.MISSING_DATA.value
    elif not required_facts and any(
        f.status == FactStatus.MISSING_DATA.value or (f.value is None and f.uncertainty_interval is None)
        for f in facts
    ):
        model_status = FactStatus.MISSING_DATA.value
    elif (
        not internal_consistency
        or any(f.status == FactStatus.UNRESOLVED_ABSTAIN.value for f in required_facts)
        or bool(invalidated_nodes)
        or (not required_facts and any(f.status == FactStatus.UNRESOLVED_ABSTAIN.value for f in facts))
    ):
        model_status = FactStatus.UNRESOLVED_ABSTAIN.value
    elif not required_facts:
        model_status = FactStatus.UNRESOLVED_ABSTAIN.value
    elif open_minor or any(f.status == FactStatus.CONTESTED.value for f in facts):
        model_status = FactStatus.CONTESTED.value
    else:
        model_status = FactStatus.SUPPORTED.value

    any_fact_conflicted = any(
        f.status in (FactStatus.CONTRADICTED.value, FactStatus.CONTESTED.value)
        for f in facts
    )
    required_invalidated = any(
        f.validity == NodeValidity.INVALIDATED.value
        for f in required_facts
    )
    evidence_grounded = (
        bool(required_facts)
        and not has_unresolved_missing
        and not any_fact_conflicted
        and not required_invalidated
        and not open_material_or_critical
        and all(
            len(f.provenance) >= 1
            and any(
                p.source_quality in (SourceQuality.PRIMARY.value, SourceQuality.SECONDARY.value)
                and _ref_fresh(p, as_of_dt)
                for p in f.provenance
            )
            for f in required_facts
        )
    )

    required_has_synthetic = any(
        p.source_quality == SourceQuality.SYNTHETIC.value
        for f in required_facts
        for p in f.provenance
    )
    externally_verified = (
        bool(required_facts)
        and model_status == FactStatus.SUPPORTED.value
        and internal_consistency
        and not has_unresolved_missing
        and not invalidated_nodes
        and not required_has_synthetic
        and not any(f.status in (FactStatus.CONTRADICTED.value, FactStatus.CONTESTED.value) for f in facts)
        and all(c.resolution_status != ResolutionStatus.OPEN.value for c in contradictions)
        and all(
            any(
                p.externally_verified
                and p.source_quality == SourceQuality.PRIMARY.value
                and bool(p.verification_ref)
                and _ref_fresh(p, as_of_dt)
                for p in f.provenance
            )
            for f in required_facts
        )
    )

    return {
        "internal_consistency": internal_consistency,
        "consistency_findings": consistency_findings,
        "provenance_complete": provenance_complete,
        "evidence_grounded": evidence_grounded,
        "has_synthetic_provenance": has_synthetic_provenance,
        "externally_verified": externally_verified,
        "has_unresolved_missing": has_unresolved_missing,
        "model_status": model_status,
    }


def _dedup_assumptions(assumptions: Iterable[str]) -> tuple[str, ...]:
    if isinstance(assumptions, (str, bytes)):
        raise WorldModelError("assumptions must be an iterable of strings, not a bare string")
    out: list[str] = []
    seen: set[str] = set()
    for item in assumptions:
        cleaned = _require_nonempty_str(item, "assumption", max_len=MAX_TEXT_CHARS)
        if cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    if len(out) > MAX_ASSUMPTIONS:
        raise WorldModelError(f"too many assumptions: {len(out)} > {MAX_ASSUMPTIONS}")
    return tuple(out)


def _normalize_disagreements(disagreements_with: Iterable[str]) -> tuple[str, ...]:
    if isinstance(disagreements_with, (str, bytes)):
        raise WorldModelError("disagreements_with must be an iterable of version IDs, not a bare string")
    ids = sorted({_require_id(v, "disagreements_with") for v in disagreements_with})
    if len(ids) > MAX_DISAGREEMENTS:
        raise WorldModelError(f"too many disagreements_with entries: {len(ids)} > {MAX_DISAGREEMENTS}")
    return tuple(ids)


def _build_version_semantic_payload(
    *,
    world_model_id: str,
    parent_version_id: str | None,
    framing_id: str,
    assumptions: tuple[str, ...],
    disagreements_with: tuple[str, ...],
    facts: tuple[WorldFact, ...],
    causal_edges: tuple[CausalEdge, ...],
    contradictions: tuple[ContradictionRecord, ...],
    invalidated_nodes: tuple[str, ...],
    newly_invalidated_nodes: tuple[str, ...],
    changed_fact_key: str | None,
    metrics: dict[str, Any],
    as_of: str | None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "world_model_id": world_model_id,
        "parent_version_id": parent_version_id,
        "framing_id": framing_id,
        "assumptions": list(assumptions),
        "disagreements_with": list(disagreements_with),
        "facts": [f.to_dict() for f in facts],
        "causal_edges": [e.to_dict() for e in causal_edges],
        "contradiction_ids": [c.contradiction_id for c in contradictions],
        "contradictions_digest": digest([c.to_dict() for c in contradictions]),
        "invalidated_nodes": list(invalidated_nodes),
        "newly_invalidated_nodes": list(newly_invalidated_nodes),
        "changed_fact_key": changed_fact_key,
        "internal_consistency": metrics["internal_consistency"],
        "consistency_findings": list(metrics["consistency_findings"]),
        "provenance_complete": metrics["provenance_complete"],
        "evidence_grounded": metrics["evidence_grounded"],
        "has_synthetic_provenance": metrics["has_synthetic_provenance"],
        "externally_verified": metrics["externally_verified"],
        "has_unresolved_missing": metrics["has_unresolved_missing"],
        "model_status": metrics["model_status"],
        "truth_note": TRUTH_NOTE,
        "as_of": as_of,
        "authority_created": False,
    }


def _contradiction_payload(
    world_model_id: str,
    version_id: str,
    record: ContradictionRecord,
) -> dict[str, Any]:
    data = record.to_dict()
    return {
        "schema_version": SCHEMA_VERSION,
        "world_model_id": world_model_id,
        "version_id": version_id,
        **data,
        "authority_created": False,
    }


def _record_version_internal(
    journal: Journal,
    world_model_id: str,
    *,
    framing_id: str,
    facts: Iterable[WorldFact],
    causal_edges: Iterable[CausalEdge] = (),
    assumptions: Iterable[str] = (),
    contradictions: Iterable[ContradictionRecord] = (),
    parent_version_id: str | None = None,
    disagreements_with: Iterable[str] = (),
    version_id: str | None = None,
    changed_fact_key: str | None = None,
    newly_invalidated_nodes: Iterable[str] = (),
    strict_units: bool = True,
    validate_refs: bool = True,
    as_of: str | None = None,
    sensitivity: str | None = None,
    causal_parent: str | None = None,
    private_secrets: Iterable[str] = (),
    _extra_precheck_payloads: Iterable[Any] = (),
    _parent_event_id_override: str | None = None,
) -> tuple[WorldModelVersion, Any, tuple[str, ...]]:
    secrets_t = _materialize_secrets(private_secrets)
    wm_id = _require_id(world_model_id, "world_model_id")
    fr_id = _require_id(framing_id, "framing_id")
    if sensitivity is not None and (type(sensitivity) is not str or sensitivity not in SENSITIVITY):
        raise WorldModelError(f"invalid sensitivity: {sensitivity!r} not in {SENSITIVITY}")
    if parent_version_id is not None:
        _require_id(parent_version_id, "parent_version_id")
    if changed_fact_key is not None:
        _require_fact_key(changed_fact_key, "changed_fact_key")
    if as_of is not None:
        _parse_iso_aware(as_of, "as_of")
    if version_id is not None:
        _require_id(version_id, "version_id")
    if version_id is not None and parent_version_id is not None and version_id == parent_version_id:
        raise WorldModelError("version cannot be its own parent")

    fact_list = list(facts)
    if len(fact_list) > MAX_FACTS:
        raise WorldModelError(f"too many facts: {len(fact_list)} > {MAX_FACTS}")
    fact_map: dict[str, WorldFact] = {}
    for f in fact_list:
        if not isinstance(f, WorldFact):
            raise WorldModelError("facts items must be WorldFact instances")
        if f.fact_key in fact_map:
            raise WorldModelError(f"duplicate fact_key: {f.fact_key!r}")
        fact_map[f.fact_key] = f
    facts_sorted = tuple(fact_map[k] for k in sorted(fact_map))

    edge_list = list(causal_edges)
    if len(edge_list) > MAX_EDGES:
        raise WorldModelError(f"too many causal edges: {len(edge_list)} > {MAX_EDGES}")
    validate_dag(fact_map.keys(), edge_list)
    edges_sorted = tuple(sorted(edge_list, key=lambda e: (e.source, e.target, e.mechanism)))

    ctr_list = list(contradictions)
    if len(ctr_list) > MAX_CONTRADICTIONS:
        raise WorldModelError(f"too many contradictions: {len(ctr_list)} > {MAX_CONTRADICTIONS}")
    ctr_map: dict[str, ContradictionRecord] = {}
    for c in ctr_list:
        if not isinstance(c, ContradictionRecord):
            raise WorldModelError("contradictions items must be ContradictionRecord instances")
        if c.contradiction_id in ctr_map:
            raise WorldModelError(f"duplicate contradiction_id: {c.contradiction_id!r}")
        unknown_keys = [k for k in c.fact_keys if k not in fact_map]
        if unknown_keys:
            raise WorldModelError(
                f"contradiction {c.contradiction_id!r} references unknown fact_keys: {unknown_keys}"
            )
        ctr_map[c.contradiction_id] = c
    ctrs_sorted = tuple(ctr_map[cid] for cid in sorted(ctr_map))

    assumptions_t = _dedup_assumptions(assumptions)
    disagreements_t = _normalize_disagreements(disagreements_with)
    if version_id is not None and version_id in disagreements_t:
        raise WorldModelError("version cannot list itself in disagreements_with")

    invalidated_t = tuple(sorted(f.fact_key for f in facts_sorted if f.validity == NodeValidity.INVALIDATED.value))
    newly_inv_t = tuple(sorted({_require_fact_key(k, "newly_invalidated_node") for k in newly_invalidated_nodes}))

    eff_sensitivity = "internal" if sensitivity is None else sensitivity
    parent_ev_id = _parent_event_id_override
    if (validate_refs and (parent_version_id is not None or disagreements_t)) or (
        parent_version_id is not None and _parent_event_id_override is None
    ):
        history = replay_world_model(journal, wm_id)
        by_id = history.by_id
        if parent_version_id is not None:
            if parent_version_id in history.incomplete_versions:
                raise WorldModelIntegrityError(
                    f"cannot fork from incomplete parent version {parent_version_id!r}"
                )
            if parent_version_id not in by_id:
                if validate_refs:
                    raise WorldModelError(f"unknown parent_version_id: {parent_version_id!r}")
            else:
                if parent_ev_id is None:
                    parent_ev_id = by_id[parent_version_id].event_id
                parent_sensitivity = _find_event_sensitivity(journal, by_id[parent_version_id].event_id)
                if sensitivity is None:
                    eff_sensitivity = parent_sensitivity
                elif SENSITIVITY.index(sensitivity) < SENSITIVITY.index(parent_sensitivity):
                    raise WorldModelError(
                        f"cannot downgrade sensitivity from {parent_sensitivity!r} to {sensitivity!r}"
                    )
        if validate_refs:
            for did in disagreements_t:
                if did not in by_id:
                    raise WorldModelError(f"unknown disagreements_with version_id: {did!r}")

    metrics = _evaluate_model_metrics(
        facts=facts_sorted,
        edges=edges_sorted,
        contradictions=ctrs_sorted,
        invalidated_nodes=invalidated_t,
        strict_units=strict_units,
        as_of=as_of,
    )

    semantic_body = _build_version_semantic_payload(
        world_model_id=wm_id,
        parent_version_id=parent_version_id,
        framing_id=fr_id,
        assumptions=assumptions_t,
        disagreements_with=disagreements_t,
        facts=facts_sorted,
        causal_edges=edges_sorted,
        contradictions=ctrs_sorted,
        invalidated_nodes=invalidated_t,
        newly_invalidated_nodes=newly_inv_t,
        changed_fact_key=changed_fact_key,
        metrics=metrics,
        as_of=as_of,
    )
    _check_json_finite(semantic_body)
    resolved_vid = version_id if version_id is not None else f"wm-{digest(semantic_body)[7:19]}"
    if parent_version_id is not None and resolved_vid == parent_version_id:
        raise WorldModelError("version cannot be its own parent")
    if resolved_vid in disagreements_t:
        raise WorldModelError("version cannot list itself in disagreements_with")

    version_payload = {**semantic_body, "version_id": resolved_vid}
    version_digest = digest(version_payload)
    version_payload["version_digest"] = version_digest

    ctr_payloads = [_contradiction_payload(wm_id, resolved_vid, c) for c in ctrs_sorted]
    for payload in [version_payload, *ctr_payloads, *_extra_precheck_payloads]:
        _guard_private_secrets(payload, secrets_t, context=VERSION_EVENT_KIND)

    effective_causal_parent = causal_parent if causal_parent is not None else parent_ev_id
    version_ev = journal.record(
        VERSION_EVENT_KIND,
        version_payload,
        key=[wm_id, resolved_vid],
        causal_parent=effective_causal_parent,
        sensitivity=eff_sensitivity,
    )

    ctr_event_ids: list[str] = []
    for c, cp in zip(ctrs_sorted, ctr_payloads):
        cev = journal.record(
            CONTRADICTION_EVENT_KIND,
            cp,
            key=[wm_id, resolved_vid, c.contradiction_id],
            causal_parent=version_ev.event_id,
            sensitivity=eff_sensitivity,
        )
        ctr_event_ids.append(cev.event_id)

    version_obj = WorldModelVersion(
        schema_version=SCHEMA_VERSION,
        world_model_id=wm_id,
        version_id=resolved_vid,
        parent_version_id=parent_version_id,
        framing_id=fr_id,
        assumptions=assumptions_t,
        disagreements_with=disagreements_t,
        facts=facts_sorted,
        causal_edges=edges_sorted,
        contradictions=ctrs_sorted,
        invalidated_nodes=invalidated_t,
        newly_invalidated_nodes=newly_inv_t,
        changed_fact_key=changed_fact_key,
        internal_consistency=metrics["internal_consistency"],
        consistency_findings=metrics["consistency_findings"],
        provenance_complete=metrics["provenance_complete"],
        evidence_grounded=metrics["evidence_grounded"],
        has_synthetic_provenance=metrics["has_synthetic_provenance"],
        externally_verified=metrics["externally_verified"],
        has_unresolved_missing=metrics["has_unresolved_missing"],
        model_status=metrics["model_status"],
        truth_note=TRUTH_NOTE,
        as_of=as_of,
        version_digest=version_digest,
        event_id=version_ev.event_id,
        authority_created=False,
    )
    return version_obj, version_ev, tuple(ctr_event_ids)


def record_version(
    journal: Journal,
    world_model_id: str,
    *,
    framing_id: str,
    facts: Iterable[WorldFact],
    causal_edges: Iterable[CausalEdge] = (),
    assumptions: Iterable[str] = (),
    contradictions: Iterable[ContradictionRecord] = (),
    parent_version_id: str | None = None,
    disagreements_with: Iterable[str] = (),
    version_id: str | None = None,
    strict_units: bool = True,
    validate_refs: bool = True,
    as_of: str | None = None,
    sensitivity: str | None = None,
    causal_parent: str | None = None,
    private_secrets: Iterable[str] = (),
) -> WorldModelVersion:
    """Validate and append one immutable :class:`WorldModelVersion` onto ``Journal``."""
    version_obj, _, _ = _record_version_internal(
        journal,
        world_model_id,
        framing_id=framing_id,
        facts=facts,
        causal_edges=causal_edges,
        assumptions=assumptions,
        contradictions=contradictions,
        parent_version_id=parent_version_id,
        disagreements_with=disagreements_with,
        version_id=version_id,
        strict_units=strict_units,
        validate_refs=validate_refs,
        as_of=as_of,
        sensitivity=sensitivity,
        causal_parent=causal_parent,
        private_secrets=private_secrets,
    )
    return version_obj


def _find_event_sensitivity(journal: Journal, event_id: str | None) -> str:
    if event_id is None:
        return "internal"
    ev = journal.spine.latest(event_id)
    if ev is not None and ev.sensitivity in SENSITIVITY:
        return ev.sensitivity
    return "internal"


def apply_fact_change(
    journal: Journal,
    world_model_id: str,
    fact_key: str,
    new_fact: WorldFact,
    *,
    parent_version_id: str | None = None,
    version_id: str | None = None,
    framing_id: str | None = None,
    assumptions: Iterable[str] | None = None,
    disagreements_with: Iterable[str] | None = None,
    contradictions: Iterable[ContradictionRecord] = (),
    resolved_contradictions: Iterable[ContradictionRecord] = (),
    reason: str = "governing fact updated",
    allow_new_fact: bool = False,
    allow_unit_change: bool = False,
    strict_units: bool = True,
    as_of: str | None | object = _UNSET,
    sensitivity: str | None = None,
    private_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Fork a new world-model version on a fact change and invalidate only downstream nodes."""
    secrets_t = _materialize_secrets(private_secrets)
    wm_id = _require_id(world_model_id, "world_model_id")
    fk = _require_fact_key(fact_key, "fact_key")
    if not isinstance(new_fact, WorldFact):
        raise WorldModelError("new_fact must be a WorldFact instance")
    if new_fact.fact_key != fk:
        raise WorldModelError(f"new_fact.fact_key {new_fact.fact_key!r} != fact_key {fk!r}")
    reason_str = _require_nonempty_str(reason, "reason", max_len=MAX_TEXT_CHARS)
    allow_new = _require_bool(allow_new_fact, "allow_new_fact")
    allow_unit = _require_bool(allow_unit_change, "allow_unit_change")

    history = replay_world_model(journal, wm_id)
    if not history.versions:
        raise WorldModelError(f"unknown world_model_id: {wm_id!r}")
    by_id = history.by_id

    if parent_version_id is not None:
        _require_id(parent_version_id, "parent_version_id")
        if parent_version_id not in by_id:
            raise WorldModelError(f"unknown parent_version_id: {parent_version_id!r}")
        parent = by_id[parent_version_id]
    else:
        if not history.heads:
            raise WorldModelIntegrityError(
                f"world model {wm_id!r} has no head versions (possible parent cycle)"
            )
        if len(history.heads) > 1:
            raise WorldModelError(
                f"ambiguous parent version; multiple competing heads exist: {list(history.heads)}"
            )
        parent = by_id[history.heads[0]]

    if parent.version_id in history.incomplete_versions:
        raise WorldModelIntegrityError(
            f"cannot fork from incomplete parent version {parent.version_id!r}"
        )

    old_fact = parent.fact_map.get(fk)
    if old_fact is None and not allow_new:
        raise WorldModelError(f"unknown fact_key {fk!r} (pass allow_new_fact=True to add)")

    eff_framing = parent.framing_id if framing_id is None else _require_id(framing_id, "framing_id")
    eff_assumptions = parent.assumptions if assumptions is None else _dedup_assumptions(assumptions)
    eff_disagreements = (
        parent.disagreements_with
        if disagreements_with is None
        else _normalize_disagreements(disagreements_with)
    )
    eff_as_of = parent.as_of if as_of is _UNSET else as_of
    if eff_as_of is not None:
        _parse_iso_aware(eff_as_of, "as_of")
    parent_sensitivity = _find_event_sensitivity(journal, parent.event_id)
    eff_sensitivity = parent_sensitivity if sensitivity is None else sensitivity
    if type(eff_sensitivity) is not str or eff_sensitivity not in SENSITIVITY:
        raise WorldModelError(f"invalid sensitivity: {eff_sensitivity!r} not in {SENSITIVITY}")
    if SENSITIVITY.index(eff_sensitivity) < SENSITIVITY.index(parent_sensitivity):
        raise WorldModelError(
            f"cannot downgrade sensitivity from {parent_sensitivity!r} to {eff_sensitivity!r}"
        )

    new_ctrs = list(contradictions)
    res_ctrs = list(resolved_contradictions)

    # No-op check (only when old_fact exists and is NOT currently INVALIDATED, so
    # explicitly recomputing a previously invalidated node always heals it).
    if (
        old_fact is not None
        and old_fact.validity != NodeValidity.INVALIDATED.value
        and canonical(_fact_semantic_dict(new_fact)) == canonical(_fact_semantic_dict(old_fact))
        and not new_ctrs
        and not res_ctrs
        and eff_framing == parent.framing_id
        and eff_assumptions == parent.assumptions
        and eff_disagreements == parent.disagreements_with
        and eff_as_of == parent.as_of
        and eff_sensitivity == parent_sensitivity
    ):
        return {
            "changed": False,
            "version_forked": False,
            "world_model_id": wm_id,
            "version": parent,
            "parent_version_id": parent.version_id,
            "changed_fact_key": fk,
            "newly_invalidated_nodes": (),
            "invalidated_nodes": parent.invalidated_nodes,
            "unaffected_nodes": (),
            "version_event_id": parent.event_id,
            "invalidated_event_id": None,
            "contradiction_event_ids": (),
            "authority_created": False,
        }

    # Contradiction inheritance: never silently drop open parent contradictions.
    parent_ctrs_by_id: dict[str, ContradictionRecord] = {c.contradiction_id: c for c in parent.contradictions}
    merged_ctrs: dict[str, ContradictionRecord] = dict(parent_ctrs_by_id)
    seen_resolved: set[str] = set()
    for rc in res_ctrs:
        if not isinstance(rc, ContradictionRecord):
            raise WorldModelError("resolved_contradictions items must be ContradictionRecord instances")
        if rc.contradiction_id in seen_resolved:
            raise WorldModelError(f"duplicate resolved contradiction_id: {rc.contradiction_id!r}")
        if rc.contradiction_id not in parent_ctrs_by_id:
            raise WorldModelError(f"cannot resolve unknown contradiction_id: {rc.contradiction_id!r}")
        prev = parent_ctrs_by_id[rc.contradiction_id]
        if prev.resolution_status != ResolutionStatus.OPEN.value:
            raise WorldModelError(
                f"contradiction {rc.contradiction_id!r} is already resolved ({prev.resolution_status})"
            )
        if rc.resolution_status == ResolutionStatus.OPEN.value:
            raise WorldModelError(
                f"resolved contradiction {rc.contradiction_id!r} cannot have resolution_status='OPEN'"
            )
        if (
            rc.fact_keys != prev.fact_keys
            or rc.kind != prev.kind
            or rc.description != prev.description
            or rc.severity != prev.severity
            or canonical([p.to_dict() for p in rc.positions])
            != canonical([p.to_dict() for p in prev.positions])
        ):
            raise WorldModelError(
                f"resolved contradiction {rc.contradiction_id!r} must preserve immutable parent fields "
                "(fact_keys, kind, description, positions, severity)"
            )
        seen_resolved.add(rc.contradiction_id)
        merged_ctrs[rc.contradiction_id] = rc

    for nc in new_ctrs:
        if not isinstance(nc, ContradictionRecord):
            raise WorldModelError("contradictions items must be ContradictionRecord instances")
        if nc.contradiction_id in merged_ctrs:
            raise WorldModelError(
                f"contradiction_id {nc.contradiction_id!r} already exists in parent version"
            )
        merged_ctrs[nc.contradiction_id] = nc

    if old_fact is not None and old_fact.unit_dict != new_fact.unit_dict:
        if not allow_unit:
            raise UnitMismatchError(
                f"unit change refused for {fk!r}: {old_fact.unit_dict} -> {new_fact.unit_dict}"
                " (pass allow_unit_change=True to emit UNIT_MISMATCH contradiction)"
            )
        old_pos = ContradictionPosition(
            label=f"parent:{parent.version_id}",
            value=old_fact.value,
            unit=old_fact.unit,
            uncertainty_interval=old_fact.uncertainty_interval,
            provenance=old_fact.provenance,
            source_version_id=parent.version_id,
        )
        new_pos = ContradictionPosition(
            label="updated_fact",
            value=new_fact.value,
            unit=new_fact.unit,
            uncertainty_interval=new_fact.uncertainty_interval,
            provenance=new_fact.provenance,
        )
        unit_ctr = make_contradiction(
            fact_keys=(fk,),
            kind=ContradictionKind.UNIT_MISMATCH.value,
            description=(
                f"unit changed for {fk}: {canonical(old_fact.unit_dict)} -> {canonical(new_fact.unit_dict)}"
            ),
            positions=(old_pos, new_pos),
            severity=ContradictionSeverity.MATERIAL.value,
        )
        if unit_ctr.contradiction_id in merged_ctrs:
            raise WorldModelError(
                f"auto-generated UNIT_MISMATCH contradiction_id {unit_ctr.contradiction_id!r} "
                "collides with an existing contradiction"
            )
        merged_ctrs[unit_ctr.contradiction_id] = unit_ctr

    # Minimal downstream BFS invalidation; heal fk if it was previously invalidated.
    downstream = downstream_closure(parent.causal_edges, fk)
    invalidated_set = (set(parent.invalidated_nodes) - {fk}) | set(downstream)
    invalidated_t = tuple(sorted(invalidated_set))

    new_fact_map: dict[str, WorldFact] = dict(parent.fact_map)
    new_fact_map[fk] = _clone_fact_with_validity(new_fact, NodeValidity.UPDATED.value)
    updated_facts: list[WorldFact] = []
    for k in sorted(new_fact_map):
        if k == fk:
            updated_facts.append(new_fact_map[k])
        elif k in invalidated_set:
            updated_facts.append(_clone_fact_with_validity(new_fact_map[k], NodeValidity.INVALIDATED.value))
        else:
            # Preserve VALID/UPDATED status of upstream and unrelated nodes untouched.
            updated_facts.append(new_fact_map[k])

    unaffected_nodes = tuple(sorted(set(new_fact_map) - {fk} - invalidated_set))
    old_digest = digest(_fact_semantic_dict(old_fact)) if old_fact is not None else None
    new_digest = digest(_fact_semantic_dict(new_fact))

    # Canary-check invalidation metadata before committing version event.
    inv_preview = {
        "schema_version": SCHEMA_VERSION,
        "world_model_id": wm_id,
        "parent_version_id": parent.version_id,
        "changed_fact_key": fk,
        "old_fact_digest": old_digest,
        "new_fact_digest": new_digest,
        "newly_invalidated_nodes": list(downstream),
        "invalidated_nodes": list(invalidated_t),
        "unaffected_nodes": list(unaffected_nodes),
        "reason": reason_str,
        "authority_created": False,
    }

    version_obj, version_ev, ctr_event_ids = _record_version_internal(
        journal,
        wm_id,
        framing_id=eff_framing,
        facts=updated_facts,
        causal_edges=parent.causal_edges,
        assumptions=eff_assumptions,
        contradictions=tuple(merged_ctrs[cid] for cid in sorted(merged_ctrs)),
        parent_version_id=parent.version_id,
        disagreements_with=eff_disagreements,
        version_id=version_id,
        changed_fact_key=fk,
        newly_invalidated_nodes=downstream,
        strict_units=strict_units,
        validate_refs=True,
        as_of=eff_as_of,
        sensitivity=eff_sensitivity,
        private_secrets=secrets_t,
        _extra_precheck_payloads=(inv_preview,),
        _parent_event_id_override=parent.event_id,
    )

    inv_payload = {**inv_preview, "version_id": version_obj.version_id}
    _guard_private_secrets(inv_payload, secrets_t, context=INVALIDATED_EVENT_KIND)
    inv_ev = journal.record(
        INVALIDATED_EVENT_KIND,
        inv_payload,
        key=[wm_id, version_obj.version_id, fk],
        causal_parent=version_ev.event_id,
        sensitivity=eff_sensitivity,
    )

    return {
        "changed": True,
        "version_forked": True,
        "world_model_id": wm_id,
        "version": version_obj,
        "parent_version_id": parent.version_id,
        "changed_fact_key": fk,
        "newly_invalidated_nodes": downstream,
        "invalidated_nodes": invalidated_t,
        "unaffected_nodes": unaffected_nodes,
        "version_event_id": version_ev.event_id,
        "invalidated_event_id": inv_ev.event_id,
        "contradiction_event_ids": ctr_event_ids,
        "authority_created": False,
    }


def _require_exact_keys(raw: dict[str, Any], expected: frozenset[str], label: str) -> None:
    if any(type(k) is not str for k in raw):
        raise WorldModelIntegrityError(f"{label} contains non-exact-str key")
    keys = set(raw.keys())
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise WorldModelIntegrityError(f"{label} key mismatch: missing={missing} extra={extra}")


def _provenance_from_dict(raw: Any) -> ProvenanceRef:
    if type(raw) is not dict:
        raise WorldModelIntegrityError("provenance entry must be a dict")
    _require_exact_keys(raw, _PROVENANCE_EXACT_KEYS, "provenance")
    try:
        return ProvenanceRef(
            source_ref=raw["source_ref"],
            quote=raw["quote"],
            span_start=raw["span_start"],
            span_end=raw["span_end"],
            source_digest=raw["source_digest"],
            source_quality=raw["source_quality"],
            externally_verified=raw["externally_verified"],
            verification_ref=raw["verification_ref"],
            expires_at=raw["expires_at"],
        )
    except (KeyError, WorldModelError) as err:
        raise WorldModelIntegrityError(f"corrupted ProvenanceRef in journal: {err}") from err


def _interval_from_dict(raw: Any) -> UncertaintyInterval | None:
    if raw is None:
        return None
    if type(raw) is not dict:
        raise WorldModelIntegrityError("uncertainty_interval must be a dict or None")
    _require_exact_keys(raw, _INTERVAL_EXACT_KEYS, "uncertainty_interval")
    try:
        return UncertaintyInterval(
            low=raw["low"],
            high=raw["high"],
            confidence=raw["confidence"],
            method=raw["method"],
        )
    except (KeyError, WorldModelError) as err:
        raise WorldModelIntegrityError(f"corrupted UncertaintyInterval in journal: {err}") from err


def _fact_from_dict(raw: Any) -> WorldFact:
    if type(raw) is not dict:
        raise WorldModelIntegrityError("fact entry must be a dict")
    _require_exact_keys(raw, _FACT_EXACT_KEYS, "fact")
    try:
        prov_raw = raw["provenance"]
        if type(prov_raw) is not list:
            raise WorldModelIntegrityError("fact.provenance must be a list")
        prov = tuple(_provenance_from_dict(p) for p in prov_raw)
        unit_tuple = _normalize_unit_tuple(raw["unit"], exc=WorldModelIntegrityError)
        interval = _interval_from_dict(raw["uncertainty_interval"])
        obj = object.__new__(WorldFact)
        object.__setattr__(obj, "fact_key", raw["fact_key"])
        object.__setattr__(obj, "unit", unit_tuple)
        object.__setattr__(obj, "status", raw["status"])
        object.__setattr__(obj, "value", raw["value"])
        object.__setattr__(obj, "uncertainty_interval", interval)
        object.__setattr__(obj, "provenance", prov)
        object.__setattr__(obj, "unit_label", raw["unit_label"])
        object.__setattr__(obj, "required", raw["required"])
        object.__setattr__(obj, "formula_term", raw["formula_term"])
        object.__setattr__(obj, "notes", raw["notes"])
        object.__setattr__(obj, "validity", raw["validity"])
        obj._validate(allow_invalidated=True, exc=WorldModelIntegrityError)
        return obj
    except KeyError as err:
        raise WorldModelIntegrityError(f"missing key in journal fact payload: {err}") from err


def _edge_from_dict(raw: Any) -> CausalEdge:
    if type(raw) is not dict:
        raise WorldModelIntegrityError("causal_edge entry must be a dict")
    _require_exact_keys(raw, _EDGE_EXACT_KEYS, "causal_edge")
    try:
        prov_raw = raw["provenance"]
        if type(prov_raw) is not list:
            raise WorldModelIntegrityError("edge.provenance must be a list")
        prov = tuple(_provenance_from_dict(p) for p in prov_raw)
        return CausalEdge(
            source=raw["source"],
            target=raw["target"],
            mechanism=raw["mechanism"],
            sign=raw["sign"],
            strength=raw["strength"],
            provenance=prov,
        )
    except (KeyError, WorldModelError) as err:
        raise WorldModelIntegrityError(f"corrupted CausalEdge in journal: {err}") from err


def _position_from_dict(raw: Any) -> ContradictionPosition:
    if type(raw) is not dict:
        raise WorldModelIntegrityError("contradiction position must be a dict")
    _require_exact_keys(raw, _POSITION_EXACT_KEYS, "contradiction position")
    try:
        prov_raw = raw["provenance"]
        if type(prov_raw) is not list:
            raise WorldModelIntegrityError("position.provenance must be a list")
        prov = tuple(_provenance_from_dict(p) for p in prov_raw)
        unit_tuple = _normalize_unit_tuple(raw["unit"], exc=WorldModelIntegrityError)
        interval = _interval_from_dict(raw["uncertainty_interval"])
        return ContradictionPosition(
            label=raw["label"],
            value=raw["value"],
            unit=unit_tuple,
            uncertainty_interval=interval,
            provenance=prov,
            source_version_id=raw["source_version_id"],
        )
    except (KeyError, WorldModelError) as err:
        raise WorldModelIntegrityError(f"corrupted ContradictionPosition in journal: {err}") from err


def _contradiction_from_dict(raw: dict[str, Any]) -> ContradictionRecord:
    try:
        sv = raw.get("schema_version")
        if type(sv) is not str or sv != SCHEMA_VERSION:
            raise WorldModelIntegrityError(f"unexpected contradiction schema_version: {sv!r}")
        if raw.get("authority_created") is not False:
            raise WorldModelIntegrityError("contradiction authority_created must be strictly False")
        _require_exact_keys(raw, _CONTRADICTION_EXACT_KEYS, "contradiction")
        _require_id(raw["world_model_id"], "world_model_id", exc=WorldModelIntegrityError)
        _require_id(raw["version_id"], "version_id", exc=WorldModelIntegrityError)
        fk_raw = raw["fact_keys"]
        pos_raw = raw["positions"]
        refs_raw = raw["resolution_evidence_refs"]
        if type(fk_raw) is not list or type(pos_raw) is not list or type(refs_raw) is not list:
            raise WorldModelIntegrityError("contradiction list fields must be JSON lists")
        positions = tuple(_position_from_dict(p) for p in pos_raw)
        ctr = ContradictionRecord(
            contradiction_id=raw["contradiction_id"],
            fact_keys=tuple(fk_raw),
            kind=raw["kind"],
            description=raw["description"],
            positions=positions,
            severity=raw["severity"],
            resolution_status=raw["resolution_status"],
            resolution_note=raw["resolution_note"],
            resolution_evidence_refs=tuple(refs_raw),
        )
        if tuple(fk_raw) != ctr.fact_keys:
            raise WorldModelIntegrityError("contradiction.fact_keys must be strictly sorted unique")
        return ctr
    except (KeyError, WorldModelError) as err:
        raise WorldModelIntegrityError(f"corrupted ContradictionRecord in journal: {err}") from err


def _invalidation_from_dict(raw: dict[str, Any], event_id: str) -> InvalidationRecord:
    try:
        sv = raw.get("schema_version")
        if type(sv) is not str or sv != SCHEMA_VERSION:
            raise WorldModelIntegrityError(f"unexpected invalidation schema_version: {sv!r}")
        if raw.get("authority_created") is not False:
            raise WorldModelIntegrityError("invalidation authority_created must be strictly False")
        _require_exact_keys(raw, _INVALIDATION_EXACT_KEYS, "invalidation")
        for list_field in ("newly_invalidated_nodes", "invalidated_nodes", "unaffected_nodes"):
            val = raw[list_field]
            if type(val) is not list:
                raise WorldModelIntegrityError(f"invalidation.{list_field} must be a list")
        newly_inv_t = tuple(
            _require_fact_key(k, "newly_invalidated_node", exc=WorldModelIntegrityError)
            for k in raw["newly_invalidated_nodes"]
        )
        inv_nodes_t = tuple(
            _require_fact_key(k, "invalidated_node", exc=WorldModelIntegrityError)
            for k in raw["invalidated_nodes"]
        )
        unaffected_t = tuple(
            _require_fact_key(k, "unaffected_node", exc=WorldModelIntegrityError)
            for k in raw["unaffected_nodes"]
        )
        for field_name, vals in (
            ("newly_invalidated_nodes", newly_inv_t),
            ("invalidated_nodes", inv_nodes_t),
            ("unaffected_nodes", unaffected_t),
        ):
            if vals != tuple(sorted(set(vals))):
                raise WorldModelIntegrityError(
                    f"invalidation.{field_name} must be strictly sorted unique fact keys"
                )
        return InvalidationRecord(
            schema_version=raw["schema_version"],
            world_model_id=raw["world_model_id"],
            version_id=raw["version_id"],
            parent_version_id=raw["parent_version_id"],
            changed_fact_key=raw["changed_fact_key"],
            old_fact_digest=raw["old_fact_digest"],
            new_fact_digest=raw["new_fact_digest"],
            newly_invalidated_nodes=newly_inv_t,
            invalidated_nodes=inv_nodes_t,
            unaffected_nodes=unaffected_t,
            reason=raw["reason"],
            event_id=event_id,
            authority_created=raw["authority_created"],
        )
    except KeyError as err:
        raise WorldModelIntegrityError(f"missing key in journal invalidation payload: {err}") from err


def _str_list(raw: Any, label: str) -> tuple[str, ...]:
    if type(raw) is not list or not all(type(x) is str for x in raw):
        raise WorldModelIntegrityError(f"{label} must be a list of exact strings")
    return tuple(raw)


def replay_world_model(journal: Journal, world_model_id: str) -> WorldModelHistory:
    """Deterministically reconstruct one world model's full DAG history from ``Journal``."""
    wm_id = _require_id(world_model_id, "world_model_id")
    ignored_spoofed = 0
    version_events: list[tuple[str, dict[str, Any]]] = []
    ctrs_by_ver: dict[str, dict[str, ContradictionRecord]] = {}
    invs_by_ver: dict[str, dict[str, InvalidationRecord]] = {}

    for ev in journal.replay("world_model."):
        payload = ev.payload
        if type(payload) is not dict:
            continue
        if type(payload.get("world_model_id")) is not str or payload.get("world_model_id") != wm_id:
            continue

        if ev.type == f"greg.{VERSION_EVENT_KIND}":
            vid = payload.get("version_id")
            if type(vid) is not str or ev.event_id != fact_id(VERSION_EVENT_KIND, [wm_id, vid]):
                ignored_spoofed += 1
                continue
            version_events.append((ev.event_id, payload))

        elif ev.type == f"greg.{CONTRADICTION_EVENT_KIND}":
            vid = payload.get("version_id")
            cid = payload.get("contradiction_id")
            if (
                type(vid) is not str
                or type(cid) is not str
                or ev.event_id != fact_id(CONTRADICTION_EVENT_KIND, [wm_id, vid, cid])
            ):
                ignored_spoofed += 1
                continue
            ctr = _contradiction_from_dict(payload)
            ver_bucket = ctrs_by_ver.setdefault(vid, {})
            if cid in ver_bucket:
                raise WorldModelIntegrityError(f"duplicate contradiction event {cid!r} for version {vid!r}")
            ver_bucket[cid] = ctr

        elif ev.type == f"greg.{INVALIDATED_EVENT_KIND}":
            vid = payload.get("version_id")
            fk = payload.get("changed_fact_key")
            if (
                type(vid) is not str
                or type(fk) is not str
                or ev.event_id != fact_id(INVALIDATED_EVENT_KIND, [wm_id, vid, fk])
            ):
                ignored_spoofed += 1
                continue
            inv = _invalidation_from_dict(payload, ev.event_id)
            inv_bucket = invs_by_ver.setdefault(vid, {})
            if fk in inv_bucket:
                raise WorldModelIntegrityError(
                    f"duplicate invalidation event for fact {fk!r} in version {vid!r}"
                )
            inv_bucket[fk] = inv

    versions: list[WorldModelVersion] = []
    seen_vids: set[str] = set()
    incomplete: set[str] = set()
    final_ctrs_map: dict[str, tuple[ContradictionRecord, ...]] = {}
    final_invs_map: dict[str, tuple[InvalidationRecord, ...]] = {}

    for ev_id, payload in version_events:
        sv = payload.get("schema_version")
        if type(sv) is not str or sv != SCHEMA_VERSION:
            raise WorldModelIntegrityError(f"unexpected version schema_version: {sv!r}")
        if payload.get("authority_created") is not False:
            raise WorldModelIntegrityError("version authority_created must be strictly False")
        vid = _require_id(payload.get("version_id"), "version_id", exc=WorldModelIntegrityError)
        if vid in seen_vids:
            raise WorldModelIntegrityError(f"duplicate version_id in journal: {vid!r}")
        seen_vids.add(vid)

        stored_digest = payload.get("version_digest")
        if type(stored_digest) is not str or not DIGEST_RE.fullmatch(stored_digest):
            raise WorldModelIntegrityError(f"invalid version_digest for {vid!r}")
        body_for_digest = {k: v for k, v in payload.items() if k != "version_digest"}
        try:
            computed_digest = digest(body_for_digest)
        except (TypeError, ValueError) as err:
            raise WorldModelIntegrityError(f"non-canonical version payload for {vid!r}: {err}") from err
        if computed_digest != stored_digest:
            raise WorldModelIntegrityError(
                f"version_digest mismatch for {vid!r}: stored={stored_digest} computed={computed_digest}"
            )

        _require_exact_keys(payload, _VERSION_EXACT_KEYS, f"version {vid!r}")

        parent_vid = payload["parent_version_id"]
        if parent_vid is not None:
            _require_id(parent_vid, "parent_version_id", exc=WorldModelIntegrityError)
            if parent_vid == vid:
                raise WorldModelIntegrityError(f"version {vid!r} cannot be its own parent")
        fr_id = _require_id(payload["framing_id"], "framing_id", exc=WorldModelIntegrityError)
        assumptions_t = _str_list(payload["assumptions"], "assumptions")
        if len(assumptions_t) > MAX_ASSUMPTIONS:
            raise WorldModelIntegrityError(
                f"version {vid!r} exceeds MAX_ASSUMPTIONS={MAX_ASSUMPTIONS}"
            )
        for a in assumptions_t:
            _require_nonempty_str(a, "assumption", max_len=MAX_TEXT_CHARS, exc=WorldModelIntegrityError)
        if len(set(assumptions_t)) != len(assumptions_t):
            raise WorldModelIntegrityError(f"version {vid!r} contains duplicate assumptions")

        disagreements_t = _str_list(payload["disagreements_with"], "disagreements_with")
        if len(disagreements_t) > MAX_DISAGREEMENTS:
            raise WorldModelIntegrityError(
                f"version {vid!r} exceeds MAX_DISAGREEMENTS={MAX_DISAGREEMENTS}"
            )
        for did in disagreements_t:
            _require_id(did, "disagreements_with", exc=WorldModelIntegrityError)
        if disagreements_t != tuple(sorted(set(disagreements_t))):
            raise WorldModelIntegrityError(
                f"version {vid!r} disagreements_with must be sorted unique version IDs"
            )
        if vid in disagreements_t:
            raise WorldModelIntegrityError(f"version {vid!r} lists itself in disagreements_with")

        facts_raw = payload["facts"]
        edges_raw = payload["causal_edges"]
        if type(facts_raw) is not list or type(edges_raw) is not list:
            raise WorldModelIntegrityError(f"version {vid!r} facts and causal_edges must be lists")
        if len(facts_raw) > MAX_FACTS:
            raise WorldModelIntegrityError(f"version {vid!r} exceeds MAX_FACTS={MAX_FACTS}")
        if len(edges_raw) > MAX_EDGES:
            raise WorldModelIntegrityError(f"version {vid!r} exceeds MAX_EDGES={MAX_EDGES}")

        facts_t = tuple(_fact_from_dict(f) for f in facts_raw)
        fact_keys_seen = [f.fact_key for f in facts_t]
        if len(set(fact_keys_seen)) != len(fact_keys_seen):
            raise WorldModelIntegrityError(f"version {vid!r} contains duplicate fact_keys")
        if fact_keys_seen != sorted(fact_keys_seen):
            raise WorldModelIntegrityError(f"version {vid!r} facts must be sorted by fact_key")
        fact_map = {f.fact_key: f for f in facts_t}

        edges_t = tuple(_edge_from_dict(e) for e in edges_raw)
        edge_sort_keys = [(e.source, e.target, e.mechanism) for e in edges_t]
        if edge_sort_keys != sorted(edge_sort_keys):
            raise WorldModelIntegrityError(f"version {vid!r} causal_edges must be canonically sorted")
        try:
            validate_dag(fact_map.keys(), edges_t)
        except WorldModelError as err:
            raise WorldModelIntegrityError(f"version {vid!r} invalid causal DAG: {err}") from err

        expected_ctr_ids = list(_str_list(payload["contradiction_ids"], "contradiction_ids"))
        if len(expected_ctr_ids) > MAX_CONTRADICTIONS:
            raise WorldModelIntegrityError(
                f"version {vid!r} exceeds MAX_CONTRADICTIONS={MAX_CONTRADICTIONS}"
            )
        for cid in expected_ctr_ids:
            _require_id(cid, "contradiction_id", exc=WorldModelIntegrityError)
        if len(set(expected_ctr_ids)) != len(expected_ctr_ids):
            raise WorldModelIntegrityError(f"version {vid!r} has duplicate contradiction_ids")
        if expected_ctr_ids != sorted(expected_ctr_ids):
            raise WorldModelIntegrityError(f"version {vid!r} contradiction_ids must be sorted")
        expected_ctr_digest = payload["contradictions_digest"]
        if type(expected_ctr_digest) is not str or not DIGEST_RE.fullmatch(expected_ctr_digest):
            raise WorldModelIntegrityError(f"version {vid!r} has invalid contradictions_digest")

        found_ctr_map = ctrs_by_ver.get(vid, {})
        extra_ctrs = set(found_ctr_map) - set(expected_ctr_ids)
        if extra_ctrs:
            raise WorldModelIntegrityError(
                f"version {vid!r} has unexpected contradiction events: {sorted(extra_ctrs)}"
            )
        missing_ctrs = set(expected_ctr_ids) - set(found_ctr_map)
        if missing_ctrs:
            incomplete.add(vid)
            ver_ctrs = tuple(found_ctr_map[cid] for cid in sorted(found_ctr_map))
        else:
            ver_ctrs = tuple(found_ctr_map[cid] for cid in sorted(expected_ctr_ids))
            actual_ctr_digest = digest([c.to_dict() for c in ver_ctrs])
            if actual_ctr_digest != expected_ctr_digest:
                raise WorldModelIntegrityError(
                    f"version {vid!r} contradictions_digest mismatch: "
                    f"expected={expected_ctr_digest} actual={actual_ctr_digest}"
                )
        for c in ver_ctrs:
            if any(k not in fact_map for k in c.fact_keys):
                raise WorldModelIntegrityError(
                    f"contradiction {c.contradiction_id!r} references unknown fact key in version {vid!r}"
                )

        inv_nodes_t = tuple(
            _require_fact_key(k, "invalidated_node", exc=WorldModelIntegrityError)
            for k in _str_list(payload["invalidated_nodes"], "invalidated_nodes")
        )
        if inv_nodes_t != tuple(sorted(set(inv_nodes_t))):
            raise WorldModelIntegrityError(
                f"version {vid!r} invalidated_nodes must be sorted unique fact keys"
            )
        actual_inv_nodes = tuple(sorted(f.fact_key for f in facts_t if f.validity == NodeValidity.INVALIDATED.value))
        if inv_nodes_t != actual_inv_nodes:
            raise WorldModelIntegrityError(
                f"version {vid!r} invalidated_nodes mismatch: stored={inv_nodes_t} facts={actual_inv_nodes}"
            )
        newly_inv_t = tuple(
            _require_fact_key(k, "newly_invalidated_node", exc=WorldModelIntegrityError)
            for k in _str_list(payload["newly_invalidated_nodes"], "newly_invalidated_nodes")
        )
        if newly_inv_t != tuple(sorted(set(newly_inv_t))):
            raise WorldModelIntegrityError(
                f"version {vid!r} newly_invalidated_nodes must be sorted unique fact keys"
            )
        changed_fk = payload["changed_fact_key"]
        if changed_fk is not None:
            _require_fact_key(changed_fk, "changed_fact_key", exc=WorldModelIntegrityError)
            if parent_vid is None:
                raise WorldModelIntegrityError(
                    f"root version {vid!r} cannot specify changed_fact_key={changed_fk!r}"
                )
            if changed_fk not in fact_map:
                raise WorldModelIntegrityError(
                    f"version {vid!r} changed_fact_key {changed_fk!r} not in facts"
                )
            expected_newly = downstream_closure(edges_t, changed_fk)
            if newly_inv_t != expected_newly:
                raise WorldModelIntegrityError(
                    f"version {vid!r} newly_invalidated_nodes mismatch: "
                    f"stored={newly_inv_t} expected={expected_newly}"
                )
        elif newly_inv_t:
            raise WorldModelIntegrityError(
                f"version {vid!r} cannot specify newly_invalidated_nodes without changed_fact_key"
            )

        as_of_val = payload["as_of"]
        if as_of_val is not None:
            _parse_iso_aware(as_of_val, "as_of", exc=WorldModelIntegrityError)

        bool_fields = (
            "internal_consistency",
            "provenance_complete",
            "evidence_grounded",
            "has_synthetic_provenance",
            "externally_verified",
            "has_unresolved_missing",
        )
        for bf in bool_fields:
            _require_bool(payload[bf], bf, exc=WorldModelIntegrityError)
        findings_t = _str_list(payload["consistency_findings"], "consistency_findings")
        model_status = _validate_enum(
            payload["model_status"], _FACT_STATUS_VALUES, "model_status", exc=WorldModelIntegrityError
        )
        truth_note = _require_nonempty_str(payload["truth_note"], "truth_note", exc=WorldModelIntegrityError)
        if truth_note != TRUTH_NOTE:
            raise WorldModelIntegrityError(f"version {vid!r} truth_note mismatch")

        try:
            recomputed = _evaluate_model_metrics(
                facts=facts_t,
                edges=edges_t,
                contradictions=ver_ctrs,
                invalidated_nodes=inv_nodes_t,
                strict_units=False,
                as_of=as_of_val,
            )
        except WorldModelError as err:
            raise WorldModelIntegrityError(
                f"version {vid!r} metric recomputation failed: {err}"
            ) from err
        if not missing_ctrs:
            for metric_key, expected_val in recomputed.items():
                if metric_key == "consistency_findings":
                    if findings_t != expected_val:
                        raise WorldModelIntegrityError(
                            f"version {vid!r} consistency_findings mismatch: "
                            f"stored={findings_t} computed={expected_val}"
                        )
                else:
                    stored_val = payload[metric_key]
                    if stored_val != expected_val or type(stored_val) is not type(expected_val):
                        raise WorldModelIntegrityError(
                            f"version {vid!r} metric {metric_key!r} mismatch: "
                            f"stored={stored_val!r} computed={expected_val!r}"
                        )
        else:
            for exact_key in (
                "has_synthetic_provenance",
                "provenance_complete",
                "has_unresolved_missing",
            ):
                stored_val = payload[exact_key]
                expected_val = recomputed[exact_key]
                if stored_val != expected_val or type(stored_val) is not type(expected_val):
                    raise WorldModelIntegrityError(
                        f"version {vid!r} metric {exact_key!r} mismatch: "
                        f"stored={stored_val!r} computed={expected_val!r}"
                    )
            for mono_key in (
                "internal_consistency",
                "evidence_grounded",
                "externally_verified",
            ):
                if payload[mono_key] is True and recomputed[mono_key] is False:
                    raise WorldModelIntegrityError(
                        f"version {vid!r} metric {mono_key!r} violates monotonicity: "
                        f"stored=True partial=False"
                    )
            missing_findings = sorted(set(recomputed["consistency_findings"]) - set(findings_t))
            if missing_findings:
                raise WorldModelIntegrityError(
                    f"version {vid!r} consistency_findings missing partial findings: {missing_findings}"
                )
            partial_status = recomputed["model_status"]
            if _MODEL_STATUS_RANK[model_status] > _MODEL_STATUS_RANK[partial_status]:
                raise WorldModelIntegrityError(
                    f"version {vid!r} model_status {model_status!r} is stronger than partial "
                    f"evaluation {partial_status!r}"
                )

        final_ctrs_map[vid] = ver_ctrs
        versions.append(
            WorldModelVersion(
                schema_version=SCHEMA_VERSION,
                world_model_id=wm_id,
                version_id=vid,
                parent_version_id=parent_vid,
                framing_id=fr_id,
                assumptions=assumptions_t,
                disagreements_with=disagreements_t,
                facts=facts_t,
                causal_edges=edges_t,
                contradictions=ver_ctrs,
                invalidated_nodes=inv_nodes_t,
                newly_invalidated_nodes=newly_inv_t,
                changed_fact_key=changed_fk,
                internal_consistency=payload["internal_consistency"],
                consistency_findings=findings_t,
                provenance_complete=payload["provenance_complete"],
                evidence_grounded=payload["evidence_grounded"],
                has_synthetic_provenance=payload["has_synthetic_provenance"],
                externally_verified=payload["externally_verified"],
                has_unresolved_missing=payload["has_unresolved_missing"],
                model_status=model_status,
                truth_note=truth_note,
                as_of=as_of_val,
                version_digest=stored_digest,
                event_id=ev_id,
                authority_created=False,
            )
        )

    by_id = {v.version_id: v for v in versions}

    # Detect any parent_version_id cycles iteratively (self-parent or multi-node).
    visit_state: dict[str, int] = {}
    for start in sorted(by_id):
        if visit_state.get(start, 0) != 0:
            continue
        path: list[str] = []
        cur: str | None = start
        while cur is not None and cur in by_id:
            st = visit_state.get(cur, 0)
            if st == 1:
                raise WorldModelIntegrityError(f"version parent cycle detected involving {cur!r}")
            if st == 2:
                break
            visit_state[cur] = 1
            path.append(cur)
            cur = by_id[cur].parent_version_id
        for node in path:
            visit_state[node] = 2

    # Strictly cross-check companion world_model.invalidated events.
    for v in versions:
        inv_bucket = invs_by_ver.get(v.version_id, {})
        ver_invs = tuple(inv_bucket[k] for k in sorted(inv_bucket))
        if v.parent_version_id is None or v.changed_fact_key is None:
            if ver_invs:
                raise WorldModelIntegrityError(
                    f"unexpected world_model.invalidated event(s) on version {v.version_id!r}"
                )
        else:
            extra_invs = sorted(k for k in inv_bucket if k != v.changed_fact_key)
            if extra_invs:
                raise WorldModelIntegrityError(
                    f"version {v.version_id!r} has unexpected invalidation event(s) for {extra_invs}"
                )
            inv = inv_bucket.get(v.changed_fact_key)
            if inv is None:
                incomplete.add(v.version_id)
            else:
                if inv.parent_version_id != v.parent_version_id:
                    raise WorldModelIntegrityError(
                        f"version {v.version_id!r} invalidation parent_version_id mismatch: "
                        f"stored={inv.parent_version_id!r} expected={v.parent_version_id!r}"
                    )
                if inv.newly_invalidated_nodes != v.newly_invalidated_nodes:
                    raise WorldModelIntegrityError(
                        f"version {v.version_id!r} invalidation newly_invalidated_nodes mismatch"
                    )
                if inv.invalidated_nodes != v.invalidated_nodes:
                    raise WorldModelIntegrityError(
                        f"version {v.version_id!r} invalidation invalidated_nodes mismatch"
                    )
                v_fmap = v.fact_map
                child_fact = v_fmap[v.changed_fact_key]
                expected_new_digest = digest(_fact_semantic_dict(child_fact))
                if inv.new_fact_digest != expected_new_digest:
                    raise WorldModelIntegrityError(
                        f"version {v.version_id!r} invalidation new_fact_digest mismatch"
                    )
                if v.parent_version_id in by_id:
                    parent_fact = by_id[v.parent_version_id].fact_map.get(v.changed_fact_key)
                    expected_old_digest = (
                        digest(_fact_semantic_dict(parent_fact)) if parent_fact is not None else None
                    )
                    if inv.old_fact_digest != expected_old_digest:
                        raise WorldModelIntegrityError(
                            f"version {v.version_id!r} invalidation old_fact_digest mismatch"
                        )
                expected_unaffected = tuple(
                    sorted(set(v_fmap) - {v.changed_fact_key} - set(v.invalidated_nodes))
                )
                if inv.unaffected_nodes != expected_unaffected:
                    raise WorldModelIntegrityError(
                        f"version {v.version_id!r} invalidation unaffected_nodes mismatch"
                    )
        final_invs_map[v.version_id] = ver_invs

    # Check orphan companion events whose version_id has no world_model.version event.
    all_orphan_ctrs = set(ctrs_by_ver) - seen_vids
    all_orphan_invs = set(invs_by_ver) - seen_vids
    incomplete.update(all_orphan_ctrs)
    incomplete.update(all_orphan_invs)
    for vid in sorted(all_orphan_ctrs):
        bucket = ctrs_by_ver[vid]
        final_ctrs_map[vid] = tuple(bucket[cid] for cid in sorted(bucket))
    for vid in sorted(all_orphan_invs):
        bucket = invs_by_ver[vid]
        final_invs_map[vid] = tuple(bucket[fk] for fk in sorted(bucket))

    children_lists: dict[str, list[str]] = {}
    parents_used: set[str] = set()
    roots: list[str] = []
    for v in versions:
        if v.parent_version_id is None:
            roots.append(v.version_id)
        else:
            parents_used.add(v.parent_version_id)
            children_lists.setdefault(v.parent_version_id, []).append(v.version_id)

    heads = tuple(sorted(v.version_id for v in versions if v.version_id not in parents_used))
    children_proxy = MappingProxyType(
        {p: tuple(sorted(kids)) for p, kids in sorted(children_lists.items())}
    )

    return WorldModelHistory(
        world_model_id=wm_id,
        versions=tuple(versions),
        roots=tuple(sorted(roots)),
        heads=heads,
        children=children_proxy,
        contradictions_by_version=MappingProxyType(final_ctrs_map),
        invalidations_by_version=MappingProxyType(final_invs_map),
        incomplete_versions=tuple(sorted(incomplete)),
        ignored_spoofed_events=ignored_spoofed,
        authority_created=False,
    )


def get_version(journal: Journal, world_model_id: str, version_id: str) -> WorldModelVersion | None:
    """Return one :class:`WorldModelVersion` by ID from ``Journal``, or ``None``."""
    _require_id(version_id, "version_id")
    history = replay_world_model(journal, world_model_id)
    if version_id in history.incomplete_versions:
        raise WorldModelIntegrityError(
            f"world model version {version_id!r} is incomplete; inspect replay_world_model()"
        )
    return history.by_id.get(version_id)


def compare_versions(version_a: WorldModelVersion, version_b: WorldModelVersion) -> dict[str, Any]:
    """Read-only structural diff preserving divergences verbatim (never averages values)."""
    if not isinstance(version_a, WorldModelVersion) or not isinstance(version_b, WorldModelVersion):
        raise WorldModelError("compare_versions requires two WorldModelVersion instances")
    map_a = version_a.fact_map
    map_b = version_b.fact_map
    keys_a = set(map_a)
    keys_b = set(map_b)
    shared = tuple(sorted(keys_a & keys_b))
    only_a = tuple(sorted(keys_a - keys_b))
    only_b = tuple(sorted(keys_b - keys_a))

    value_divergences: dict[str, dict[str, Any]] = {}
    unit_mismatches: dict[str, dict[str, Any]] = {}
    status_diffs: dict[str, dict[str, Any]] = {}

    for k in shared:
        fa, fb = map_a[k], map_b[k]
        if fa.unit_dict != fb.unit_dict:
            unit_mismatches[k] = {"a_unit": fa.unit_dict, "b_unit": fb.unit_dict}
        ia = fa.uncertainty_interval.to_dict() if fa.uncertainty_interval is not None else None
        ib = fb.uncertainty_interval.to_dict() if fb.uncertainty_interval is not None else None
        if fa.value != fb.value or type(fa.value) is not type(fb.value) or ia != ib:
            value_divergences[k] = {
                "a_value": fa.value,
                "b_value": fb.value,
                "a_interval": ia,
                "b_interval": ib,
                "a_unit": fa.unit_dict,
                "b_unit": fb.unit_dict,
                "a_status": fa.status,
                "b_status": fb.status,
            }
        if fa.status != fb.status or fa.validity != fb.validity:
            status_diffs[k] = {
                "a_status": fa.status,
                "b_status": fb.status,
                "a_validity": fa.validity,
                "b_validity": fb.validity,
            }

    set_aa = set(version_a.assumptions)
    set_ab = set(version_b.assumptions)
    def _edge_cmp_key(e: CausalEdge) -> tuple[str, str, str, str, str | None, str]:
        return (
            e.source,
            e.target,
            e.mechanism,
            e.sign,
            e.strength,
            canonical([p.to_dict() for p in e.provenance]),
        )

    def _edge_sort_key(k: tuple[str, str, str, str, str | None, str]) -> tuple[str, str, str, str, bool, str, str]:
        return (k[0], k[1], k[2], k[3], k[4] is not None, k[4] or "", k[5])

    edges_a_by_key = {_edge_cmp_key(e): e.to_dict() for e in version_a.causal_edges}
    edges_b_by_key = {_edge_cmp_key(e): e.to_dict() for e in version_b.causal_edges}
    only_a_edge_keys = sorted(set(edges_a_by_key) - set(edges_b_by_key), key=_edge_sort_key)
    only_b_edge_keys = sorted(set(edges_b_by_key) - set(edges_a_by_key), key=_edge_sort_key)
    ctr_union = tuple(
        sorted(
            {c.contradiction_id for c in version_a.contradictions}
            | {c.contradiction_id for c in version_b.contradictions}
        )
    )

    return {
        "world_model_ids": (version_a.world_model_id, version_b.world_model_id),
        "version_ids": (version_a.version_id, version_b.version_id),
        "framing_ids": (version_a.framing_id, version_b.framing_id),
        "shared_fact_keys": shared,
        "only_in_a": only_a,
        "only_in_b": only_b,
        "value_divergences": value_divergences,
        "unit_mismatches": unit_mismatches,
        "status_diffs": status_diffs,
        "assumption_diffs": {
            "only_in_a": tuple(a for a in version_a.assumptions if a not in set_ab),
            "only_in_b": tuple(b for b in version_b.assumptions if b not in set_aa),
            "shared": tuple(a for a in version_a.assumptions if a in set_ab),
        },
        "edge_diffs": {
            "only_in_a": tuple(edges_a_by_key[k] for k in only_a_edge_keys),
            "only_in_b": tuple(edges_b_by_key[k] for k in only_b_edge_keys),
        },
        "model_status": {"a": version_a.model_status, "b": version_b.model_status},
        "contradiction_ids_union": ctr_union,
        "authority_created": False,
    }


def require_grounded_values(
    version: WorldModelVersion,
    keys: Iterable[str] | None = None,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Check required (or explicit) facts without ever substituting ``0`` or defaults."""
    if not isinstance(version, WorldModelVersion):
        raise WorldModelError("version must be a WorldModelVersion instance")
    if keys is not None and isinstance(keys, (str, bytes)):
        raise WorldModelError("keys must be an iterable of fact keys, not a bare string")

    target_keys = (
        tuple(sorted({_require_fact_key(k, "key") for k in keys}))
        if keys is not None
        else tuple(f.fact_key for f in version.facts if f.required)
    )
    fmap = version.fact_map
    grounded: list[str] = []
    missing: dict[str, str] = {}

    if keys is None and not target_keys:
        missing["__required__"] = "NO_REQUIRED_FACTS"

    for k in target_keys:
        fact = fmap.get(k)
        if fact is None:
            missing[k] = "UNKNOWN_FACT"
        elif fact.validity == NodeValidity.INVALIDATED.value:
            missing[k] = "INVALIDATED"
        elif fact.status == FactStatus.MISSING_DATA.value:
            missing[k] = "MISSING_DATA"
        elif fact.status == FactStatus.UNRESOLVED_ABSTAIN.value:
            missing[k] = "UNRESOLVED_ABSTAIN"
        elif fact.value is None and fact.uncertainty_interval is None:
            missing[k] = "NO_VALUE_OR_INTERVAL"
        elif not fact.provenance:
            missing[k] = "NO_PROVENANCE"
        else:
            grounded.append(k)

    if strict and missing:
        raise MissingDataError(f"ungrounded required facts: {canonical(missing)}")

    return {
        "ok": not missing,
        "grounded": tuple(grounded),
        "missing": missing,
        "authority_created": False,
    }


def verify_provenance_against_sources(
    fact: WorldFact,
    sources: Mapping[str, str],
) -> dict[str, Any]:
    """Verify a fact's provenance digests and exact quotes/spans against source texts."""
    if not isinstance(fact, WorldFact):
        raise WorldModelError("fact must be a WorldFact instance")
    if not isinstance(sources, Mapping):
        raise WorldModelError("sources must be a Mapping[str, str]")
    if not fact.provenance:
        return {
            "ok": False,
            "fact_key": fact.fact_key,
            "checks": ({"index": 0, "source_ref": None, "ok": False, "error": "NO_PROVENANCE"},),
            "authority_created": False,
        }

    checks: list[dict[str, Any]] = []
    all_ok = True

    for idx, ref in enumerate(fact.provenance):
        if ref.source_ref not in sources:
            all_ok = False
            checks.append({"index": idx, "source_ref": ref.source_ref, "ok": False, "error": "SOURCE_NOT_PROVIDED"})
            continue
        text = sources[ref.source_ref]
        if type(text) is not str:
            all_ok = False
            checks.append({"index": idx, "source_ref": ref.source_ref, "ok": False, "error": "INVALID_SOURCE_TEXT"})
            continue
        if ref.source_digest is not None and digest(text) != ref.source_digest:
            all_ok = False
            checks.append({"index": idx, "source_ref": ref.source_ref, "ok": False, "error": "DIGEST_MISMATCH"})
            continue
        if ref.span_start is not None and ref.span_end is not None:
            if ref.span_end > len(text) or text[ref.span_start : ref.span_end] != ref.quote:
                all_ok = False
                checks.append(
                    {"index": idx, "source_ref": ref.source_ref, "ok": False, "error": "SPAN_QUOTE_MISMATCH"}
                )
                continue
        elif ref.quote not in text:
            all_ok = False
            checks.append({"index": idx, "source_ref": ref.source_ref, "ok": False, "error": "QUOTE_NOT_FOUND"})
            continue
        checks.append({"index": idx, "source_ref": ref.source_ref, "ok": True, "error": None})

    return {
        "ok": all_ok,
        "fact_key": fact.fact_key,
        "checks": tuple(checks),
        "authority_created": False,
    }


__all__ = [
    "SCHEMA_VERSION",
    "VERSION_EVENT_KIND",
    "CONTRADICTION_EVENT_KIND",
    "INVALIDATED_EVENT_KIND",
    "TRUTH_NOTE",
    "MAX_FACTS",
    "MAX_EDGES",
    "MAX_CONTRADICTIONS",
    "MAX_POSITIONS",
    "MAX_PROVENANCE_PER_FACT",
    "MAX_ASSUMPTIONS",
    "MAX_DISAGREEMENTS",
    "MAX_ID_CHARS",
    "MAX_TEXT_CHARS",
    "MAX_UNIT_DIMS",
    "SYNTHETIC_SOURCE_PREFIX",
    "WorldModelError",
    "MissingDataError",
    "UnitMismatchError",
    "CausalCycleError",
    "WorldModelIntegrityError",
    "FactStatus",
    "NodeValidity",
    "SourceQuality",
    "ContradictionKind",
    "ContradictionSeverity",
    "ResolutionStatus",
    "EdgeSign",
    "ProvenanceRef",
    "UncertaintyInterval",
    "WorldFact",
    "CausalEdge",
    "ContradictionPosition",
    "ContradictionRecord",
    "InvalidationRecord",
    "WorldModelVersion",
    "WorldModelHistory",
    "normalize_unit",
    "validate_dag",
    "downstream_closure",
    "make_fact",
    "make_contradiction",
    "resolve_contradiction",
    "record_version",
    "apply_fact_change",
    "replay_world_model",
    "get_version",
    "compare_versions",
    "require_grounded_values",
    "verify_provenance_against_sources",
]
