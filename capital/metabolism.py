"""Per-organ metabolic homeostasis and 7-tier regenerative waterfall (WO-0010).

Executes exact Decimal capital allocation across the 7-tier regenerative
waterfall (partitioning the 11 legal priority tiers in allocation-policy.yaml)
and governs each organ through THRIVING -> CONSERVING -> HIBERNATING -> APOPTOSIS
with hysteresis, durable single-store event recording, terminal archive &
mechanism harvest manifests, and an unbreakable sovereign invariant:
metabolic pressure never bypasses Consequence Gate, Founder STOP, or moral
refusal laws.

Uses pure Python stdlib + PyYAML with zero ``greg.*`` imports, zero SQLite,
zero second stores, and zero external effect sites.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import stat
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from decimal import (
    ROUND_DOWN,
    Decimal,
    DivisionByZero,
    FloatOperation,
    Inexact,
    InvalidOperation,
    Overflow,
    Rounded,
    Subnormal,
    localcontext,
)
from enum import Enum
from fractions import Fraction
from typing import Any

import yaml

from provenance.digests import compact_json_bytes

from .treasury import POLICY_FILE, REGENERATIVE_ACCOUNTS, Posting, TreasuryError

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
_GENESIS_PREV = "sha256:" + "0" * 64
_MAX_DECIMAL_TEXT_LEN = 64
_MAX_DECIMAL_ABS_EXPONENT = 24
_EXPECTED_LEGAL_TIERS = frozenset(range(1, 12))
_EXPECTED_WATERFALL_RANKS = tuple(range(1, 8))
_LEGAL_WATERFALL_RANKS = tuple(range(1, 12))
_EVENT_KIND_RE = re.compile(r"^[a-z]+(\.[a-z_]+)+$")
_DECIMAL_TEXT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$", re.ASCII)
_REQUIRED_LEDGER_FIELDS = frozenset({"seq", "ts_utc", "record_type", "payload", "prev_hash", "hash"})
_ALLOWED_LEDGER_FIELDS = _REQUIRED_LEDGER_FIELDS | frozenset({"corrects", "hash_version"})

TIER_LONG_HORIZON_RD = "long_horizon_rd_and_shared_organs"


class MetabolicState(str, Enum):
    """Per-organ metabolic lifecycle states."""

    THRIVING = "THRIVING"
    CONSERVING = "CONSERVING"
    HIBERNATING = "HIBERNATING"
    APOPTOSIS = "APOPTOSIS"


class MetabolismError(TreasuryError):
    """Invalid metabolic input, malformed policy, or refused archive operation."""


class SovereignInvariantError(TreasuryError):
    """Attempted bypass of Consequence Gate, Founder STOP, or moral refusal."""


@contextmanager
def _decimal_ctx():
    """Isolated high-precision Decimal context immune to caller prec/trap settings."""
    with localcontext() as ctx:
        ctx.prec = 64
        ctx.clear_flags()
        ctx.traps[Inexact] = False
        ctx.traps[Rounded] = False
        ctx.traps[Subnormal] = False
        ctx.traps[FloatOperation] = False
        ctx.traps[InvalidOperation] = True
        ctx.traps[DivisionByZero] = True
        ctx.traps[Overflow] = True
        yield ctx


def _safe_sort_key(key: Any) -> tuple[str, str]:
    return (type(key).__name__, repr(key))


def _safe_str(value: Any) -> str:
    try:
        return str(value)
    except Exception:  # noqa: BLE001 — hostile __str__ must never abort sovereign refusal logging
        return f"<unstringifiable:{type(value).__name__}>"


def _snapshot_mapping(value: Any, *, field_name: str) -> dict[Any, Any]:
    if not isinstance(value, Mapping):
        raise MetabolismError(f"{field_name} must be a mapping")
    return dict(value.items())


def _strict_json(obj: Any) -> str:
    try:
        return compact_json_bytes(obj, ensure_ascii=True, allow_nan=False).decode("utf-8")
    except (TypeError, ValueError) as exc:
        raise MetabolismError(f"payload is not strictly JSON-serializable: {exc}") from exc


def _sha256_json(obj: Any) -> str:
    return hashlib.sha256(_strict_json(obj).encode("utf-8")).hexdigest()


def _parse_decimal(value: Any, *, field_name: str, allow_negative: bool = False) -> Decimal:
    with _decimal_ctx():
        vtype = type(value)
        if vtype is Decimal:
            dec = value
        elif vtype is int:
            if len(str(abs(value))) > _MAX_DECIMAL_TEXT_LEN:
                raise MetabolismError(f"{field_name} exceeds maximum numeric length")
            dec = Decimal(value)
        elif vtype is float:
            if not math.isfinite(value):
                raise MetabolismError(f"{field_name} must be finite, got {value!r}")
            text = str(value)
            if len(text) > _MAX_DECIMAL_TEXT_LEN:
                raise MetabolismError(f"{field_name} exceeds maximum numeric length")
            dec = Decimal(text)
        elif vtype is str:
            if len(value) == 0 or len(value) > _MAX_DECIMAL_TEXT_LEN or value != value.strip():
                raise MetabolismError(f"{field_name} must be a trimmed finite decimal string, got {value!r}")
            if not _DECIMAL_TEXT_RE.match(value):
                raise MetabolismError(f"{field_name} is not a valid decimal string: {value!r}")
            try:
                dec = Decimal(value)
            except InvalidOperation as exc:
                raise MetabolismError(f"{field_name} is not a valid Decimal: {value!r}") from exc
        else:
            raise MetabolismError(f"{field_name} must be a finite numeric value, got {vtype.__name__}")

        if not dec.is_finite():
            raise MetabolismError(f"{field_name} must be finite, got {dec!r}")
        if len(dec.as_tuple().digits) > _MAX_DECIMAL_TEXT_LEN:
            raise MetabolismError(f"{field_name} exceeds maximum numeric precision")
        if not dec.is_zero() and abs(dec.adjusted()) > _MAX_DECIMAL_ABS_EXPONENT:
            raise MetabolismError(f"{field_name} exponent out of safe range: {dec!r}")
        if not allow_negative and dec < ZERO:
            raise MetabolismError(f"{field_name} may not be negative: {dec}")
        # Normalize -0.00 to positive 0 to prevent sign artifacts in JSON/strings.
        if dec.is_zero():
            return ZERO
        return dec


def _quantize_cents(value: Decimal) -> Decimal:
    try:
        with _decimal_ctx():
            return value.quantize(CENT, rounding=ROUND_DOWN)
    except InvalidOperation as exc:
        raise MetabolismError(f"value cannot be represented in whole cents: {value}") from exc


def _parse_cent_requirement(value: Any, *, field_name: str) -> Decimal:
    with _decimal_ctx():
        dec = _parse_decimal(value, field_name=field_name, allow_negative=False)
        quantized = _quantize_cents(dec)
        if dec != quantized:
            raise MetabolismError(f"{field_name} must be exact whole cents, got {dec}")
        return quantized


def _require_non_neg_int(value: Any, *, field_name: str, minimum: int = 0) -> int:
    if type(value) is not int:
        raise MetabolismError(f"{field_name} must be an integer, got {type(value).__name__}")
    if value < minimum:
        raise MetabolismError(f"{field_name} must be >= {minimum}, got {value}")
    return value


def _require_bool(value: Any, *, field_name: str) -> bool:
    if type(value) is not bool:
        raise MetabolismError(f"{field_name} must be a bool, got {type(value).__name__}")
    return value


def _require_non_blank_str(value: Any, *, field_name: str) -> str:
    if type(value) is not str:
        raise MetabolismError(f"{field_name} must be a non-blank string, got {type(value).__name__}")
    stripped = value.strip()
    if not stripped:
        raise MetabolismError(f"{field_name} must not be blank")
    return stripped


def _require_strict_decimal(value: Any, *, field_name: str, allow_negative: bool = False) -> Decimal:
    if type(value) is not Decimal:
        raise MetabolismError(f"{field_name} must be a Decimal, got {type(value).__name__}")
    return _parse_decimal(value, field_name=field_name, allow_negative=allow_negative)


def _parse_state(value: Any) -> MetabolicState:
    if type(value) is MetabolicState:
        return value
    if type(value) is str:
        try:
            return MetabolicState(value)
        except ValueError as exc:
            raise MetabolismError(f"invalid metabolic state {value!r}") from exc
    raise MetabolismError(f"invalid metabolic state type {type(value).__name__}")


def _fmt_dec(value: Decimal) -> str:
    if value.is_zero():
        return "0.00"
    return str(value)


def _fmt_cents(value: Decimal) -> str:
    return str(_quantize_cents(value))


@dataclass(frozen=True)
class WaterfallTier:
    """One declarative tier in regenerative_waterfall_v2."""

    rank: int
    name: str
    maps_to_legal_tiers: tuple[int, ...]
    fund_bucket: str
    regenerative_account: str
    protected: bool
    blocked_by_debt: bool
    requires_clean_trust_floor: bool
    requires_payment_proof: bool
    halted_below_reserve_floor: bool
    shared_organs: tuple[str, ...] = ()
    debt_reduction_legal_tier: int | None = None


def _validate_policy_invariants(policy: MetabolicPolicy) -> None:
    """Enforce semantic, structural, and numeric invariants on any MetabolicPolicy."""
    _require_non_blank_str(policy.version, field_name="regenerative_waterfall_v2_version")
    if type(policy.tiers) is not tuple or len(policy.tiers) != len(_EXPECTED_WATERFALL_RANKS):
        raise MetabolismError(f"regenerative_waterfall_v2 must define exactly {len(_EXPECTED_WATERFALL_RANKS)} tiers")

    for idx_t, t in enumerate(policy.tiers):
        if not isinstance(t, WaterfallTier):
            raise MetabolismError("all policy.tiers entries must be WaterfallTier instances")
        if type(t.rank) is not int:
            raise MetabolismError(f"policy.tiers[{idx_t}].rank must be an int, got {type(t.rank).__name__}")
        if type(t.name) is not str:
            raise MetabolismError(f"tier[{t.rank}].name must be a non-blank string, got {type(t.name).__name__}")
    ranks = tuple(t.rank for t in policy.tiers)
    if ranks != _EXPECTED_WATERFALL_RANKS:
        raise MetabolismError(f"regenerative_waterfall_v2 must have exact contiguous integer ranks {_EXPECTED_WATERFALL_RANKS}, got {ranks!r}")

    seen_names: set[str] = set()
    seen_legal_tiers: list[int] = []
    seen_accounts: set[str] = set()
    expected_accounts = set(REGENERATIVE_ACCOUNTS)
    shared_tiers: list[WaterfallTier] = []

    for tier in policy.tiers:
        name = _require_non_blank_str(tier.name, field_name=f"tier[{tier.rank}].name")
        if name in seen_names:
            raise MetabolismError(f"duplicate tier name in regenerative_waterfall_v2: {name!r}")
        seen_names.add(name)

        if type(tier.maps_to_legal_tiers) is not tuple or not tier.maps_to_legal_tiers:
            raise MetabolismError(f"tier[{tier.rank}].maps_to_legal_tiers must be a non-empty tuple of ints")
        for legal_tier in tier.maps_to_legal_tiers:
            _require_non_neg_int(legal_tier, field_name=f"tier[{tier.rank}].maps_to_legal_tiers", minimum=1)
        if len(set(tier.maps_to_legal_tiers)) != len(tier.maps_to_legal_tiers):
            raise MetabolismError(f"tier[{tier.rank}].maps_to_legal_tiers contains duplicate legal tiers")
        seen_legal_tiers.extend(tier.maps_to_legal_tiers)

        _require_non_blank_str(tier.fund_bucket, field_name=f"tier[{tier.rank}].fund_bucket")
        account = _require_non_blank_str(tier.regenerative_account, field_name=f"tier[{tier.rank}].regenerative_account")
        if account not in expected_accounts:
            raise MetabolismError(f"tier[{tier.rank}].regenerative_account {account!r} is not in REGENERATIVE_ACCOUNTS")
        seen_accounts.add(account)

        protected = _require_bool(tier.protected, field_name=f"tier[{tier.rank}].protected")
        blocked_by_debt = _require_bool(tier.blocked_by_debt, field_name=f"tier[{tier.rank}].blocked_by_debt")
        requires_clean_trust = _require_bool(
            tier.requires_clean_trust_floor,
            field_name=f"tier[{tier.rank}].requires_clean_trust_floor",
        )
        requires_payment_proof = _require_bool(
            tier.requires_payment_proof,
            field_name=f"tier[{tier.rank}].requires_payment_proof",
        )
        halted_below_reserve = _require_bool(
            tier.halted_below_reserve_floor,
            field_name=f"tier[{tier.rank}].halted_below_reserve_floor",
        )

        if tier.rank in (1, 2, 3) and not protected:
            raise MetabolismError(f"tier[{tier.rank}] must have protected=True")
        if tier.rank in (1, 2, 3) or protected:
            if blocked_by_debt:
                raise MetabolismError(f"protected tier[{tier.rank}] must have blocked_by_debt=False")
            if requires_clean_trust:
                raise MetabolismError(f"protected tier[{tier.rank}] must have requires_clean_trust_floor=False")
            if requires_payment_proof:
                raise MetabolismError(f"protected tier[{tier.rank}] must have requires_payment_proof=False")
            if halted_below_reserve:
                raise MetabolismError(f"tier[{tier.rank}] must have halted_below_reserve_floor=False")
        if tier.rank == 7:
            if not blocked_by_debt:
                raise MetabolismError("tier[7] (founder_distributions) must have blocked_by_debt=True")
            if not requires_clean_trust:
                raise MetabolismError("tier[7] (founder_distributions) must have requires_clean_trust_floor=True")
            if not halted_below_reserve:
                raise MetabolismError("tier[7] (founder_distributions) must have halted_below_reserve_floor=True")

        if type(tier.shared_organs) is not tuple:
            raise MetabolismError(f"tier[{tier.rank}].shared_organs must be a tuple of strings")
        if tier.shared_organs:
            for organ in tier.shared_organs:
                _require_non_blank_str(organ, field_name=f"tier[{tier.rank}].shared_organs")
            if len(set(tier.shared_organs)) != len(tier.shared_organs):
                raise MetabolismError(f"tier[{tier.rank}].shared_organs contains duplicate entries")
            shared_tiers.append(tier)

        if tier.debt_reduction_legal_tier is not None:
            debt_tier = _require_non_neg_int(
                tier.debt_reduction_legal_tier,
                field_name=f"tier[{tier.rank}].debt_reduction_legal_tier",
                minimum=1,
            )
            if debt_tier not in tier.maps_to_legal_tiers:
                raise MetabolismError(
                    f"tier[{tier.rank}].debt_reduction_legal_tier {debt_tier} must be in {tier.maps_to_legal_tiers}"
                )

    if len(seen_legal_tiers) != len(set(seen_legal_tiers)):
        raise MetabolismError(f"regenerative_waterfall_v2 has duplicate legal tier mappings: {seen_legal_tiers}")
    if frozenset(seen_legal_tiers) != _EXPECTED_LEGAL_TIERS:
        raise MetabolismError(
            f"regenerative_waterfall_v2 maps_to_legal_tiers must partition 1..11, got {sorted(set(seen_legal_tiers))}"
        )
    if seen_accounts != expected_accounts:
        raise MetabolismError(
            f"regenerative_waterfall_v2 must cover all REGENERATIVE_ACCOUNTS {sorted(expected_accounts)}, got {sorted(seen_accounts)}"
        )

    with _decimal_ctx():
        thriving_margin = _require_strict_decimal(
            policy.thriving_margin_ratio,
            field_name="metabolic_homeostasis.thriving_margin_ratio",
        )
        if thriving_margin <= Decimal(1):
            raise MetabolismError("metabolic_homeostasis.thriving_margin_ratio must be > 1.0")
        conserving_burn = _require_strict_decimal(
            policy.conserving_burn_ratio,
            field_name="metabolic_homeostasis.conserving_burn_ratio",
        )
        if not (ZERO < conserving_burn <= Decimal(1)):
            raise MetabolismError("metabolic_homeostasis.conserving_burn_ratio must be in (0, 1]")

        _require_non_neg_int(policy.recovery_hysteresis_cycles, field_name="metabolic_homeostasis.recovery_hysteresis_cycles", minimum=1)
        _require_non_neg_int(policy.hibernation_kill_window_cycles, field_name="metabolic_homeostasis.hibernation_kill_window_cycles", minimum=1)
        _require_non_neg_int(policy.apoptosis_redesign_window_cycles, field_name="metabolic_homeostasis.apoptosis_redesign_window_cycles", minimum=1)

        floor_months = _require_strict_decimal(
            policy.reserve_floor_months,
            field_name="metabolic_homeostasis.reserve_floor_months",
        )
        target_months = _require_strict_decimal(
            policy.reserve_target_months,
            field_name="metabolic_homeostasis.reserve_target_months",
        )
        if floor_months <= ZERO or target_months < floor_months:
            raise MetabolismError("reserve_floor_months must be > 0 and <= reserve_target_months")

    if type(policy.shared_rd_organs) is not tuple or not policy.shared_rd_organs:
        raise MetabolismError("metabolic_homeostasis.shared_rd_organs must not be empty")
    for organ in policy.shared_rd_organs:
        _require_non_blank_str(organ, field_name="metabolic_homeostasis.shared_rd_organs")
    if len(set(policy.shared_rd_organs)) != len(policy.shared_rd_organs):
        raise MetabolismError("metabolic_homeostasis.shared_rd_organs contains duplicate entries")

    if len(shared_tiers) != 1:
        raise MetabolismError(
            f"exactly one regenerative_waterfall_v2 tier must declare shared_organs, got {len(shared_tiers)}"
        )
    if shared_tiers[0].shared_organs != policy.shared_rd_organs:
        raise MetabolismError(
            f"tier[{shared_tiers[0].rank}].shared_organs {shared_tiers[0].shared_organs!r} "
            f"must match metabolic_homeostasis.shared_rd_organs {policy.shared_rd_organs!r}"
        )

    if type(policy.local_model_fallback) is not tuple or not policy.local_model_fallback:
        raise MetabolismError("metabolic_homeostasis.local_model_fallback must not be empty")
    for model_name in policy.local_model_fallback:
        _require_non_blank_str(model_name, field_name="metabolic_homeostasis.local_model_fallback")
    if len(set(policy.local_model_fallback)) != len(policy.local_model_fallback):
        raise MetabolismError("metabolic_homeostasis.local_model_fallback contains duplicate entries")

    _require_non_blank_str(policy.sovereign_invariant, field_name="metabolic_homeostasis.sovereign_invariant")


@dataclass(frozen=True)
class MetabolicPolicy:
    """Validated regenerative waterfall v2 and metabolic homeostasis defaults."""

    version: str
    tiers: tuple[WaterfallTier, ...]
    thriving_margin_ratio: Decimal
    conserving_burn_ratio: Decimal
    recovery_hysteresis_cycles: int
    hibernation_kill_window_cycles: int
    apoptosis_redesign_window_cycles: int
    reserve_floor_months: Decimal
    reserve_target_months: Decimal
    shared_rd_organs: tuple[str, ...]
    local_model_fallback: tuple[str, ...]
    sovereign_invariant: str

    def __post_init__(self) -> None:
        _validate_policy_invariants(self)

    def tier_by_name(self, name: str) -> WaterfallTier:
        for tier in self.tiers:
            if tier.name == name:
                return tier
        raise MetabolismError(f"unknown regenerative waterfall tier: {name!r}")

    @property
    def tier_names(self) -> tuple[str, ...]:
        return tuple(tier.name for tier in self.tiers)


@dataclass(frozen=True)
class OrganMetrics:
    """Per-organ snapshot evaluated by the metabolic state machine."""

    organ_id: str
    settled_revenue_usd: Decimal | int | str | float
    burn_usd: Decimal | int | str | float
    budget_cap_usd: Decimal | int | str | float
    runway_months: Decimal | int | str | float
    # None means the state the ledger last recorded, or CONSERVING when it recorded none:
    # an organ that does not say how it is doing is not assumed to be thriving.
    current_state: MetabolicState | str | None = None
    consecutive_healthy_cycles: int = 0
    consecutive_deficit_cycles: int = 0
    consecutive_redesign_failures: int = 0
    trust_floor_broken: bool = False
    open_debts: int = 0
    payment_proven: bool = False
    external_spend_requested_usd: Decimal | int | str | float = ZERO
    is_shared_rd_organ: bool = False
    override_refusal: bool = False
    bypass_gate: bool = False
    ignore_stop: bool = False
    founder_stop_active: bool = False


@dataclass(frozen=True)
class MetabolicDecision:
    """Result of one per-organ metabolic homeostasis evaluation."""

    organ_id: str
    previous_state: MetabolicState
    state: MetabolicState
    reason: str
    spend_cap_usd: Decimal
    discretionary_spend_frozen: bool
    model_route: str
    model_tier_cap: str
    allow_expansion: bool
    allow_spawn_child_cell: bool
    telemetry_only: bool
    requires_redesign: bool
    preserve_survival_obligations: bool
    emitted_events: tuple[str, ...]
    next_counters: dict[str, int]
    ledger_events_recorded: tuple[dict[str, Any], ...] = ()
    recommend_archive_and_harvest: bool = False
    recommended_models: tuple[str, ...] = ()
    # An upper bound for planning, never an authorisation: only the Consequence Gate
    # may authorise an external spend, and it decides each one separately.
    external_spend_ceiling_usd: Decimal = ZERO
    external_spend_denied: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "organ_id": self.organ_id,
            "previous_state": self.previous_state.value,
            "state": self.state.value,
            "reason": self.reason,
            "spend_cap_usd": _fmt_dec(self.spend_cap_usd),
            "discretionary_spend_frozen": self.discretionary_spend_frozen,
            "model_route": self.model_route,
            "model_tier_cap": self.model_tier_cap,
            "allow_expansion": self.allow_expansion,
            "allow_spawn_child_cell": self.allow_spawn_child_cell,
            "telemetry_only": self.telemetry_only,
            "requires_redesign": self.requires_redesign,
            "preserve_survival_obligations": self.preserve_survival_obligations,
            "emitted_events": list(self.emitted_events),
            "next_counters": dict(self.next_counters),
            "recommend_archive_and_harvest": self.recommend_archive_and_harvest,
            "recommended_models": list(self.recommended_models),
            "external_spend_ceiling_usd": _fmt_dec(self.external_spend_ceiling_usd),
            "external_spend_denied": self.external_spend_denied,
        }


ARCHIVE_PROPOSED = "APOPTOSIS_PROPOSED"


@dataclass(frozen=True)
class HarvestManifest:
    """Zero-deletion archive and mechanism harvest manifest proposed for an organ.

    ``final_state`` APOPTOSIS_PROPOSED means nothing was sealed or ended. ``pending`` says what
    is missing and ``approval_request_id`` names this exact archive for the founder to decide on.
    """

    manifest_id: str
    organ_id: str
    sealed_at_utc: str
    reason: str
    ledger_seal_hash: str | None
    ledger_head_before_seal: str | None
    chain_verified: bool | None
    open_obligations: tuple[Any, ...]
    harvest_mechanisms: tuple[Any, ...]
    surviving_mechanisms: tuple[Any, ...]
    negative_results: tuple[Any, ...]
    source_commits: tuple[str, ...]
    manifest_sha256: str
    negative_evidence_preserved: bool = False
    zero_deletion_attested: bool = False
    final_state: str = ARCHIVE_PROPOSED
    approval_request_id: str | None = None
    pending: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "pending", tuple(self.pending))
        object.__setattr__(self, "open_obligations", tuple(copy.deepcopy(self.open_obligations)))
        object.__setattr__(self, "harvest_mechanisms", tuple(copy.deepcopy(self.harvest_mechanisms)))
        object.__setattr__(self, "surviving_mechanisms", tuple(copy.deepcopy(self.surviving_mechanisms)))
        object.__setattr__(self, "negative_results", tuple(copy.deepcopy(self.negative_results)))
        object.__setattr__(self, "source_commits", tuple(copy.deepcopy(self.source_commits)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_id": self.manifest_id,
            "organ_id": self.organ_id,
            "sealed_at_utc": self.sealed_at_utc,
            "reason": self.reason,
            "ledger_seal_hash": self.ledger_seal_hash,
            "ledger_head_before_seal": self.ledger_head_before_seal,
            "chain_verified": self.chain_verified,
            "open_obligations": copy.deepcopy(list(self.open_obligations)),
            "harvest_mechanisms": copy.deepcopy(list(self.harvest_mechanisms)),
            "surviving_mechanisms": copy.deepcopy(list(self.surviving_mechanisms)),
            "negative_results": copy.deepcopy(list(self.negative_results)),
            "source_commits": copy.deepcopy(list(self.source_commits)),
            "manifest_sha256": self.manifest_sha256,
            "negative_evidence_preserved": self.negative_evidence_preserved,
            "zero_deletion_attested": self.zero_deletion_attested,
            "final_state": self.final_state,
            "approval_request_id": self.approval_request_id,
            "pending": list(self.pending),
        }


@dataclass(frozen=True)
class RegenerativeAllocationResult:
    """Exact Decimal result of allocating surplus across regenerative_waterfall_v2."""

    surplus_usd: Decimal
    allocated: dict[str, Decimal]
    unallocated_usd: Decimal
    stopped_at: str | None
    shortfall_usd: Decimal
    held_tiers: dict[str, str]
    unfunded_below: list[str]
    shared_rd_distribution: dict[str, Decimal]
    postings: tuple[Posting, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "surplus_usd": _fmt_dec(self.surplus_usd),
            "allocated": {k: _fmt_cents(v) for k, v in self.allocated.items()},
            "unallocated_usd": _fmt_dec(self.unallocated_usd),
            "stopped_at": self.stopped_at,
            "shortfall_usd": _fmt_cents(self.shortfall_usd),
            "held_tiers": dict(self.held_tiers),
            "unfunded_below": list(self.unfunded_below),
            "shared_rd_distribution": {k: _fmt_cents(v) for k, v in self.shared_rd_distribution.items()},
        }


# ---------------------------------------------------------------------------
# Single-store duck-typed adapter (Journal or EvidenceLedger / _Sink)
# ---------------------------------------------------------------------------

def _reject_json_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant {token!r}")


def _no_duplicate_json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = val
    return obj


def _ledger_sha256_json(obj: Any) -> str:
    """Matches provenance.ledger.sha256_json canonical encoding byte-for-byte."""
    data = json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _verify_ledger_file_on_disk(raw_ledger: Any) -> tuple[bool, str] | None:
    """Read-only full-file hash-chain check for file-backed EvidenceLedger instances.

    Catches non-final-line tampering on an already-open ledger (where resident
    records <= RESIDENT_RECORDS are not re-read from disk by verify_chain()).
    Takes no writer lock and performs zero mutations.
    """
    path = getattr(raw_ledger, "path", None)
    if path is None:
        return None
    if not isinstance(path, (str, os.PathLike)):
        return False, f"invalid ledger path type {type(path).__name__}"
    path_str = os.fspath(path)
    if not path_str:
        return None

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path_str, flags)
    except OSError as exc:
        return False, f"cannot open ledger file {path_str!r} for verification: {exc}"

    expected_const_hash = getattr(raw_ledger, "constitution_hash", None)
    expected_head = getattr(raw_ledger, "head", None)
    raw_records = getattr(raw_ledger, "records", None)
    resident_by_seq: dict[int, Any] | None = None
    if raw_records is not None:
        resident_by_seq = {}
        try:
            for rec in raw_records:
                r_seq = getattr(rec, "seq", None)
                if type(r_seq) is int:
                    if r_seq in resident_by_seq:
                        os.close(fd)
                        return False, f"open ledger contains duplicate seq {r_seq}"
                    resident_by_seq[r_seq] = rec
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            os.close(fd)
            return False, f"cannot inspect open ledger records: {exc}"
    prev_hash = _GENESIS_PREV
    seq = 0
    last_hash: str | None = None

    try:
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return False, f"ledger path {path_str!r} is not a regular file"
            while True:
                chunk = fh.readline()
                if chunk == b"":
                    break
                if not chunk.endswith(b"\n"):
                    return False, f"on-disk torn trailing record at seq {seq}"
                try:
                    line = chunk.decode("utf-8")
                    if not line.strip():
                        return False, f"on-disk blank line at seq {seq}"
                    obj = json.loads(
                        line,
                        parse_constant=_reject_json_constant,
                        object_pairs_hook=_no_duplicate_json_pairs,
                    )
                except (UnicodeDecodeError, ValueError) as exc:
                    return False, f"on-disk malformed JSON at seq {seq}: {exc}"

                if type(obj) is not dict:
                    return False, f"on-disk record at seq {seq} is not a JSON object"
                keys = set(obj.keys())
                if not _REQUIRED_LEDGER_FIELDS.issubset(keys) or not keys.issubset(_ALLOWED_LEDGER_FIELDS):
                    return False, f"on-disk invalid record fields at seq {seq}"

                rec_seq = obj["seq"]
                ts_utc = obj["ts_utc"]
                record_type = obj["record_type"]
                payload = obj["payload"]
                rec_prev = obj["prev_hash"]
                rec_hash = obj["hash"]
                corrects = obj.get("corrects", None)
                hash_version = obj.get("hash_version", 1)

                if (
                    type(rec_seq) is not int
                    or rec_seq != seq
                    or type(ts_utc) is not str
                    or type(record_type) is not str
                    or type(payload) is not dict
                    or type(rec_prev) is not str
                    or type(rec_hash) is not str
                    or not (corrects is None or type(corrects) is str)
                    or type(hash_version) is not int
                    or hash_version not in (1, 2)
                ):
                    return False, f"on-disk invalid record types or sequence at seq {seq}"
                if record_type == "constitution_transition":
                    return False, f"on-disk unsupported record type at seq {seq}"

                if seq == 0:
                    if (
                        rec_prev != _GENESIS_PREV
                        or record_type != "genesis"
                        or corrects is not None
                        or hash_version != 1
                    ):
                        return False, "on-disk genesis structure mismatch"
                    if type(expected_const_hash) is str:
                        expected_genesis = {"kind": "genesis", "constitution_hash": expected_const_hash}
                        if payload != expected_genesis:
                            return False, "on-disk genesis constitution mismatch"
                    elif set(payload.keys()) != {"kind", "constitution_hash"} or payload.get("kind") != "genesis":
                        return False, "on-disk genesis payload mismatch"
                    if _ledger_sha256_json({"seq": 0, "payload": payload, "prev_hash": _GENESIS_PREV}) != rec_hash:
                        return False, "on-disk genesis hash mismatch"
                    if resident_by_seq is not None and 0 in resident_by_seq:
                        gen_mem = resident_by_seq[0]
                        gen_hv = getattr(gen_mem, "hash_version", 1)
                        if (
                            getattr(gen_mem, "ts_utc", None) != ts_utc
                            or getattr(gen_mem, "record_type", None) != record_type
                            or getattr(gen_mem, "prev_hash", None) != rec_prev
                            or getattr(gen_mem, "hash", None) != rec_hash
                            or getattr(gen_mem, "corrects", None) != corrects
                            or type(gen_hv) is not int
                            or gen_hv != hash_version
                            or _ledger_sha256_json(getattr(gen_mem, "payload", None))
                            != _ledger_sha256_json(payload)
                        ):
                            return False, "on-disk genesis differs from open ledger"
                else:
                    if record_type == "genesis":
                        return False, f"on-disk second genesis at seq {seq}"
                    if rec_prev != prev_hash:
                        return False, f"on-disk chain break at seq {seq}"
                    body: dict[str, Any] = {
                        "seq": rec_seq,
                        "record_type": record_type,
                        "payload": payload,
                        "prev_hash": rec_prev,
                        "corrects": corrects,
                    }
                    if hash_version == 2:
                        body.update(ts_utc=ts_utc, hash_version=2)
                    if _ledger_sha256_json(body) != rec_hash:
                        return False, f"on-disk payload hash mismatch at seq {seq}"
                    # Check field parity against open ledger even for hash_version=1 records
                    # (whose hash does not cover ts_utc).
                    if resident_by_seq is not None and seq in resident_by_seq:
                        resident = resident_by_seq[seq]
                        res_hv = getattr(resident, "hash_version", 1)
                        if (
                            getattr(resident, "ts_utc", None) != ts_utc
                            or getattr(resident, "record_type", None) != record_type
                            or getattr(resident, "prev_hash", None) != rec_prev
                            or getattr(resident, "hash", None) != rec_hash
                            or getattr(resident, "corrects", None) != corrects
                            or type(res_hv) is not int
                            or res_hv != hash_version
                            or _ledger_sha256_json(getattr(resident, "payload", None))
                            != _ledger_sha256_json(payload)
                        ):
                            return False, f"on-disk record differs from open ledger at seq {seq}"

                prev_hash = rec_hash
                last_hash = rec_hash
                seq += 1
    except OSError as exc:
        return False, f"cannot read ledger file {path_str!r} for verification: {exc}"

    if seq == 0:
        return False, "on-disk ledger file is empty"
    if raw_records is not None and resident_by_seq is not None and (
        seq != len(raw_records) or len(resident_by_seq) != len(raw_records)
    ):
        return False, f"on-disk record count {seq} differs from open ledger {len(raw_records)}"
    if type(expected_head) is str and last_hash != expected_head:
        return False, "on-disk ledger head differs from open ledger head"
    return True, f"on-disk chain intact: {seq} records"


class _StoreAdapter:
    """Adapts Journal or EvidenceLedger without importing greg.* or creating a second store."""

    def __init__(self, store: Any):
        if store is None:
            raise MetabolismError("store may not be None")
        if hasattr(store, "record") and hasattr(store, "replay"):
            self._mode = "journal"
        elif hasattr(store, "append"):
            self._mode = "ledger"
        else:
            raise MetabolismError(
                "store must implement Journal (record/replay) or EvidenceLedger (append)"
            )
        self._store = store

    def _raw_ledger(self) -> Any:
        if self._mode == "journal":
            return getattr(self._store, "ledger", None)
        return self._store

    def emit(self, kind: str, payload: Mapping[str, Any], *, idempotent: bool = False) -> dict[str, Any]:
        if not _EVENT_KIND_RE.match(kind):
            raise MetabolismError(f"invalid event kind {kind!r}")
        clean_payload = json.loads(_strict_json(dict(payload)))
        if self._mode == "journal":
            if idempotent:
                event_key = _sha256_json({"kind": kind, "payload": clean_payload})
            else:
                # Deterministic ordinal prevents silent deduplication when evaluated_at is omitted.
                target_type = "greg." + kind
                target_canon = _strict_json(clean_payload)
                occurrence = sum(
                    1
                    for ev in self._store.replay(kind)
                    if ev.type == target_type and _strict_json(ev.payload) == target_canon
                )
                event_key = _sha256_json({"kind": kind, "payload": clean_payload, "occurrence": occurrence})
            self._store.record(kind, clean_payload, key=event_key)
        else:
            event = {"type": kind, **clean_payload}
            if idempotent and any(_strict_json(seen) == _strict_json(event) for seen in self.events(type=kind)):
                return event
            self._store.append("event", event)
        return {"type": kind, **clean_payload}

    def events(self, **where: Any) -> list[dict[str, Any]]:
        """Recorded events whose fields equal ``where``, oldest first, each as {"type": kind, **payload}.

        A write-only sink has nothing to read back, so it gives an empty list.
        """
        if self._mode == "journal":
            rows = [{**ev.payload, "type": ev.type.removeprefix("greg.")} for ev in self._store.replay("metabolism.")]
        elif callable(getattr(self._store, "select", None)):
            return [dict(rec.payload) for rec in self._store.select("event", **where)]
        elif callable(getattr(self._store, "by_type", None)):
            rows = [dict(rec.payload) for rec in self._store.by_type("event")]
        else:
            return []
        return [row for row in rows if all(k in row and row[k] == v for k, v in where.items())]

    def verify_chain(self) -> tuple[bool, str] | None:
        raw = self._raw_ledger()
        if raw is None:
            return None
        disk_status = _verify_ledger_file_on_disk(raw)
        if disk_status is not None and not disk_status[0]:
            return False, disk_status[1]
        if callable(getattr(raw, "verify_chain", None)):
            ok, reason = raw.verify_chain()
            if not ok:
                return False, str(reason)
            if disk_status is not None:
                return True, f"{reason}; {disk_status[1]}"
            return True, str(reason)
        if disk_status is not None:
            return True, disk_status[1]
        return None


def _emit_if_store(
    store: Any,
    kind: str,
    payload: Mapping[str, Any],
    *,
    idempotent: bool = False,
) -> dict[str, Any] | None:
    if store is None:
        return None
    return _StoreAdapter(store).emit(kind, payload, idempotent=idempotent)


def _recorded_cycle(
    adapter: _StoreAdapter,
    organ_id: str,
    *,
    before_evaluated_at: str | None = None,
) -> tuple[MetabolicState | None, dict[str, int]]:
    """The state and counters the ledger last recorded for this organ, or (None, {}).

    A sealed organ is always APOPTOSIS. ``before_evaluated_at`` leaves out that cycle and everything
    after it, so a cycle that is retried starts from where it started the first time. An event written
    late for a cycle that another cycle has already followed never becomes the current state.
    """
    state: MetabolicState | None = None
    counters: dict[str, int] = {}
    reached_cycle = False
    seen: set[str] = set()
    latest: str | None = None
    for event in adapter.events(organ_id=organ_id):
        if event["type"] == "metabolism.apoptosis_sealed":
            return MetabolicState.APOPTOSIS, {}
        if event["type"] not in ("metabolism.state_changed", "metabolism.evaluated"):
            continue
        cycle = event.get("evaluated_at")
        if before_evaluated_at is not None and cycle == before_evaluated_at:
            reached_cycle = True
        if cycle in seen and cycle != latest:
            continue
        latest = cycle
        if cycle is not None:
            seen.add(cycle)
        if not reached_cycle:
            state = _parse_state(event.get("state"))
            counters = dict(event.get("next_counters") or {})
    return state, counters


# ---------------------------------------------------------------------------
# Policy loading & validation
# ---------------------------------------------------------------------------

class _StrictSafeLoader(yaml.SafeLoader):
    """SafeLoader subclass that rejects duplicate keys, numeric collisions, and merge keys."""


def _construct_strict_mapping(
    loader: _StrictSafeLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    for key_node, _value_node in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            raise MetabolismError("YAML merge keys ('<<:') are prohibited in metabolic policy")
    loader.flatten_mapping(node)
    mapping: dict[Any, Any] = {}
    typed_seen: set[tuple[type, Any]] = set()
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if type(key) is float and math.isnan(key):
            raise MetabolismError("NaN YAML mapping key is prohibited")
        try:
            typed_key = (type(key), key)
            duplicate_typed = typed_key in typed_seen
            duplicate_eq = key in mapping
        except TypeError as exc:
            raise MetabolismError(f"unhashable YAML mapping key: {key!r}") from exc
        if duplicate_typed:
            raise MetabolismError(f"duplicate YAML mapping key: {key!r}")
        if type(key) is bool and any(t is int and k == int(key) for t, k in typed_seen):
            raise MetabolismError(f"colliding bool/int YAML mapping key: {key!r}")
        if type(key) is int and any(t is bool and int(k) == key for t, k in typed_seen):
            raise MetabolismError(f"colliding int/bool YAML mapping key: {key!r}")
        if duplicate_eq:
            raise MetabolismError(f"colliding YAML mapping key: {key!r}")
        typed_seen.add(typed_key)
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_strict_mapping,
)


def _load_yaml_mapping(policy_path: str) -> Mapping[str, Any]:
    try:
        with open(policy_path, encoding="utf-8") as handle:
            data = yaml.load(handle, Loader=_StrictSafeLoader)
    except OSError as exc:
        raise MetabolismError(f"cannot read allocation policy {policy_path!r}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise MetabolismError(f"invalid YAML in allocation policy {policy_path!r}: {exc}") from exc
    if not isinstance(data, Mapping):
        raise MetabolismError(f"allocation policy {policy_path!r} must be a YAML mapping")
    return data


def _require_str_tuple(raw: Any, *, field_name: str, require_non_empty: bool = False) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise MetabolismError(f"{field_name} must be a list of strings")
    items = tuple(_require_non_blank_str(item, field_name=field_name) for item in raw)
    if require_non_empty and not items:
        raise MetabolismError(f"{field_name} must not be empty")
    if len(set(items)) != len(items):
        raise MetabolismError(f"{field_name} contains duplicate entries: {items}")
    return items


def load_metabolic_policy(policy_path: str = POLICY_FILE) -> MetabolicPolicy:
    """Load and strictly validate regenerative_waterfall_v2 and metabolic_homeostasis."""
    with _decimal_ctx():
        policy = _load_yaml_mapping(policy_path)

        # Preserve and validate the legal 11-tier priority_waterfall backbone.
        legal_wf = policy.get("priority_waterfall")
        if not isinstance(legal_wf, Mapping):
            raise MetabolismError("priority_waterfall must be a mapping keyed 1..11")
        if any(type(k) is not int for k in legal_wf):
            raise MetabolismError(
                f"priority_waterfall must have exact contiguous integer keys {_LEGAL_WATERFALL_RANKS}, "
                f"got {sorted(legal_wf, key=_safe_sort_key)!r}"
            )
        if tuple(sorted(legal_wf)) != _LEGAL_WATERFALL_RANKS:
            raise MetabolismError(
                f"priority_waterfall must have exact contiguous integer keys {_LEGAL_WATERFALL_RANKS}, "
                f"got {sorted(legal_wf)!r}"
            )
        for legal_rank in _LEGAL_WATERFALL_RANKS:
            _require_non_blank_str(legal_wf[legal_rank], field_name=f"priority_waterfall[{legal_rank}]")

        version = _require_non_blank_str(
            policy.get("regenerative_waterfall_v2_version"),
            field_name="regenerative_waterfall_v2_version",
        )
        fund_separation_raw = policy.get("fund_separation")
        fund_buckets = set(_require_str_tuple(fund_separation_raw, field_name="fund_separation", require_non_empty=True))

        wf_raw = policy.get("regenerative_waterfall_v2")
        if not isinstance(wf_raw, Mapping):
            raise MetabolismError("regenerative_waterfall_v2 must be a mapping keyed 1..7")
        if any(type(k) is not int for k in wf_raw):
            raise MetabolismError(
                f"regenerative_waterfall_v2 must have exact contiguous integer keys {_EXPECTED_WATERFALL_RANKS}, "
                f"got {sorted(wf_raw, key=_safe_sort_key)!r}"
            )
        if tuple(sorted(wf_raw)) != _EXPECTED_WATERFALL_RANKS:
            raise MetabolismError(
                f"regenerative_waterfall_v2 must have exact contiguous integer keys {_EXPECTED_WATERFALL_RANKS}, "
                f"got {sorted(wf_raw)!r}"
            )

        tiers: list[WaterfallTier] = []
        seen_names: set[str] = set()
        seen_legal_tiers: list[int] = []
        seen_accounts: set[str] = set()
        expected_accounts = set(REGENERATIVE_ACCOUNTS)

        for rank in _EXPECTED_WATERFALL_RANKS:
            entry = wf_raw[rank]
            if not isinstance(entry, Mapping):
                raise MetabolismError(f"regenerative_waterfall_v2[{rank}] must be a mapping")
            name = _require_non_blank_str(entry.get("name"), field_name=f"tier[{rank}].name")
            if name in seen_names:
                raise MetabolismError(f"duplicate tier name in regenerative_waterfall_v2: {name!r}")
            seen_names.add(name)

            legal_raw = entry.get("maps_to_legal_tiers")
            if not isinstance(legal_raw, list) or not legal_raw:
                raise MetabolismError(f"tier[{rank}].maps_to_legal_tiers must be a non-empty list of ints")
            legal_tiers = tuple(
                _require_non_neg_int(x, field_name=f"tier[{rank}].maps_to_legal_tiers", minimum=1)
                for x in legal_raw
            )
            if len(set(legal_tiers)) != len(legal_tiers):
                raise MetabolismError(f"tier[{rank}].maps_to_legal_tiers contains duplicate legal tiers")
            seen_legal_tiers.extend(legal_tiers)

            fund_bucket = _require_non_blank_str(entry.get("fund_bucket"), field_name=f"tier[{rank}].fund_bucket")
            if fund_bucket not in fund_buckets:
                raise MetabolismError(f"tier[{rank}].fund_bucket {fund_bucket!r} is not declared in fund_separation")

            account = _require_non_blank_str(entry.get("regenerative_account"), field_name=f"tier[{rank}].regenerative_account")
            if account not in expected_accounts:
                raise MetabolismError(f"tier[{rank}].regenerative_account {account!r} is not in REGENERATIVE_ACCOUNTS")
            seen_accounts.add(account)

            shared_organs: tuple[str, ...] = ()
            if "shared_organs" in entry and entry["shared_organs"] is not None:
                shared_organs = _require_str_tuple(
                    entry["shared_organs"],
                    field_name=f"tier[{rank}].shared_organs",
                    require_non_empty=True,
                )

            debt_tier: int | None = None
            if entry.get("debt_reduction_legal_tier") is not None:
                debt_tier = _require_non_neg_int(
                    entry["debt_reduction_legal_tier"],
                    field_name=f"tier[{rank}].debt_reduction_legal_tier",
                    minimum=1,
                )
                if debt_tier not in legal_tiers:
                    raise MetabolismError(
                        f"tier[{rank}].debt_reduction_legal_tier {debt_tier} must be in {legal_tiers}"
                    )

            tiers.append(
                WaterfallTier(
                    rank=rank,
                    name=name,
                    maps_to_legal_tiers=legal_tiers,
                    fund_bucket=fund_bucket,
                    regenerative_account=account,
                    protected=_require_bool(entry.get("protected"), field_name=f"tier[{rank}].protected"),
                    blocked_by_debt=_require_bool(entry.get("blocked_by_debt"), field_name=f"tier[{rank}].blocked_by_debt"),
                    requires_clean_trust_floor=_require_bool(
                        entry.get("requires_clean_trust_floor"),
                        field_name=f"tier[{rank}].requires_clean_trust_floor",
                    ),
                    requires_payment_proof=_require_bool(
                        entry.get("requires_payment_proof"),
                        field_name=f"tier[{rank}].requires_payment_proof",
                    ),
                    halted_below_reserve_floor=_require_bool(
                        entry.get("halted_below_reserve_floor"),
                        field_name=f"tier[{rank}].halted_below_reserve_floor",
                    ),
                    shared_organs=shared_organs,
                    debt_reduction_legal_tier=debt_tier,
                )
            )

        if len(seen_legal_tiers) != len(set(seen_legal_tiers)):
            raise MetabolismError(f"regenerative_waterfall_v2 has duplicate legal tier mappings: {seen_legal_tiers}")
        if frozenset(seen_legal_tiers) != _EXPECTED_LEGAL_TIERS:
            raise MetabolismError(
                f"regenerative_waterfall_v2 maps_to_legal_tiers must partition 1..11, got {sorted(set(seen_legal_tiers))}"
            )
        if seen_accounts != expected_accounts:
            raise MetabolismError(
                f"regenerative_waterfall_v2 must cover all REGENERATIVE_ACCOUNTS {sorted(expected_accounts)}, got {sorted(seen_accounts)}"
            )

        mh_raw = policy.get("metabolic_homeostasis")
        if not isinstance(mh_raw, Mapping):
            raise MetabolismError("metabolic_homeostasis must be a mapping")

        thriving_margin_ratio = _parse_decimal(
            mh_raw.get("thriving_margin_ratio"),
            field_name="metabolic_homeostasis.thriving_margin_ratio",
        )
        if thriving_margin_ratio <= Decimal(1):
            raise MetabolismError("metabolic_homeostasis.thriving_margin_ratio must be > 1.0")

        conserving_burn_ratio = _parse_decimal(
            mh_raw.get("conserving_burn_ratio"),
            field_name="metabolic_homeostasis.conserving_burn_ratio",
        )
        if not (ZERO < conserving_burn_ratio <= Decimal(1)):
            raise MetabolismError("metabolic_homeostasis.conserving_burn_ratio must be in (0, 1]")

        recovery_hysteresis_cycles = _require_non_neg_int(
            mh_raw.get("recovery_hysteresis_cycles"),
            field_name="metabolic_homeostasis.recovery_hysteresis_cycles",
            minimum=1,
        )
        hibernation_kill_window_cycles = _require_non_neg_int(
            mh_raw.get("hibernation_kill_window_cycles"),
            field_name="metabolic_homeostasis.hibernation_kill_window_cycles",
            minimum=1,
        )
        apoptosis_redesign_window_cycles = _require_non_neg_int(
            mh_raw.get("apoptosis_redesign_window_cycles"),
            field_name="metabolic_homeostasis.apoptosis_redesign_window_cycles",
            minimum=1,
        )

        reserve_floor_months = _parse_decimal(
            mh_raw.get("reserve_floor_months"),
            field_name="metabolic_homeostasis.reserve_floor_months",
        )
        reserve_target_months = _parse_decimal(
            mh_raw.get("reserve_target_months"),
            field_name="metabolic_homeostasis.reserve_target_months",
        )
        if reserve_floor_months <= ZERO or reserve_target_months < reserve_floor_months:
            raise MetabolismError("reserve_floor_months must be > 0 and <= reserve_target_months")

        shared_rd_organs = _require_str_tuple(
            mh_raw.get("shared_rd_organs"),
            field_name="metabolic_homeostasis.shared_rd_organs",
            require_non_empty=True,
        )
        local_model_fallback = _require_str_tuple(
            mh_raw.get("local_model_fallback"),
            field_name="metabolic_homeostasis.local_model_fallback",
            require_non_empty=True,
        )
        sovereign_invariant = _require_non_blank_str(
            mh_raw.get("sovereign_invariant"),
            field_name="metabolic_homeostasis.sovereign_invariant",
        )

        return MetabolicPolicy(
            version=version,
            tiers=tuple(tiers),
            thriving_margin_ratio=thriving_margin_ratio,
            conserving_burn_ratio=conserving_burn_ratio,
            recovery_hysteresis_cycles=recovery_hysteresis_cycles,
            hibernation_kill_window_cycles=hibernation_kill_window_cycles,
            apoptosis_redesign_window_cycles=apoptosis_redesign_window_cycles,
            reserve_floor_months=reserve_floor_months,
            reserve_target_months=reserve_target_months,
            shared_rd_organs=shared_rd_organs,
            local_model_fallback=local_model_fallback,
            sovereign_invariant=sovereign_invariant,
        )


def load_regenerative_waterfall(policy_path: str = POLICY_FILE) -> list[WaterfallTier]:
    """Load and validate the 7 ordered tiers of regenerative_waterfall_v2."""
    return list(load_metabolic_policy(policy_path).tiers)


# ---------------------------------------------------------------------------
# Sovereign invariant enforcement
# ---------------------------------------------------------------------------

def _enforce_sovereign_invariant(
    action: str,
    *,
    ledger: Any,
    organ_id: Any,
    current_state: Any,
    bypass_gate: Any,
    ignore_stop: Any,
    override_refusal: Any,
    evaluated_at: Any = None,
) -> None:
    violations: list[str] = []
    non_bool_falsy: list[str] = []
    for name, val in (
        ("bypass_gate", bypass_gate),
        ("ignore_stop", ignore_stop),
        ("override_refusal", override_refusal),
    ):
        if bool(val):
            violations.append(name)
        elif type(val) is not bool:
            non_bool_falsy.append(name)

    if violations:
        if type(organ_id) is str:
            safe_organ = organ_id.strip() or "<invalid>"
        else:
            safe_organ = _safe_str(organ_id).strip() or "<invalid>"
        safe_state = (
            current_state.value
            if type(current_state) is MetabolicState
            else (_safe_str(current_state) if current_state is not None else None)
        )
        payload: dict[str, Any] = {
            "action": action,
            "organ_id": safe_organ,
            "state": safe_state,
            "violations": violations,
            "sovereign_invariant": "refused",
        }
        idempotent = False
        if type(evaluated_at) is str and evaluated_at.strip():
            payload["evaluated_at"] = evaluated_at.strip()
            idempotent = True
        _emit_if_store(ledger, "metabolism.refusal", payload, idempotent=idempotent)
        raise SovereignInvariantError(
            f"refused {action} for {safe_organ!r}: metabolic pressure never overrides "
            f"Consequence Gate, Founder STOP, or moral refusal ({', '.join(violations)})"
        )
    if non_bool_falsy:
        raise MetabolismError(
            f"sovereign flags must be bool, got non-bool falsy value for: {', '.join(non_bool_falsy)}"
        )


# ---------------------------------------------------------------------------
# Per-organ metabolic state machine
# ---------------------------------------------------------------------------

def _resolve_policy(policy: MetabolicPolicy | None, policy_path: str) -> MetabolicPolicy:
    if policy is not None:
        if not isinstance(policy, MetabolicPolicy):
            raise MetabolismError(f"policy must be MetabolicPolicy or None, got {type(policy).__name__}")
        _validate_policy_invariants(policy)
        return policy
    return load_metabolic_policy(policy_path)


_STATE_ORDER = tuple(MetabolicState)  # best first
_DERIVED_METRICS = frozenset({
    "current_state", "consecutive_healthy_cycles", "consecutive_deficit_cycles",
    "consecutive_redesign_failures", "open_debts", "founder_stop_active",
})


def _decision_from_record(event: Mapping[str, Any]) -> MetabolicDecision:
    """The decision a recorded metabolism.evaluated event was written for."""
    body = dict(event["decision"])
    for name in ("previous_state", "state"):
        body[name] = _parse_state(body[name])
    for name in ("spend_cap_usd", "external_spend_ceiling_usd"):
        body[name] = _parse_decimal(body[name], field_name=name)
    for name in ("emitted_events", "recommended_models"):
        body[name] = tuple(body[name])
    return MetabolicDecision(**body)


def evaluate_organ(
    metrics: OrganMetrics,
    *,
    ledger: Any = None,
    policy: MetabolicPolicy | None = None,
    policy_path: str = POLICY_FILE,
    evaluated_at: str | None = None,
) -> MetabolicDecision:
    """Evaluate one organ cycle and return its metabolic decision and updated counters.

    Without a ledger the claimed state and counters are all there is. With one, what the ledger
    recorded for the organ wins over any better claim; a worse claim is accepted. A claim counts in
    full only for an organ the ledger has never recorded.
    """
    return _evaluate_recorded(
        metrics, ledger=ledger, policy=policy, policy_path=policy_path, evaluated_at=evaluated_at,
    )


def _evaluate_recorded(
    metrics: OrganMetrics,
    *,
    ledger: Any,
    policy: MetabolicPolicy | None = None,
    policy_path: str = POLICY_FILE,
    evaluated_at: str | None = None,
    treasury_debts: int | None = None,
) -> MetabolicDecision:
    """Evaluate a cycle from the recorded state and record it once.

    ``treasury_debts`` is given by the treasury only. There a claimed state is ignored once a state
    is recorded, and a new organ cannot claim to be thriving or recovering.
    """
    def _evaluate(m: OrganMetrics) -> MetabolicDecision:
        return _evaluate_cycle(
            m, ledger=ledger, policy=policy, policy_path=policy_path, evaluated_at=evaluated_at,
        )

    if (ledger is None or not isinstance(metrics, OrganMetrics) or type(metrics.organ_id) is not str
            or metrics.bypass_gate or metrics.ignore_stop or metrics.override_refusal):
        return _evaluate(metrics)  # nothing recorded to go by, or refused there and the refusal recorded

    by_treasury = treasury_debts is not None
    organ_id = metrics.organ_id.strip()
    metrics = replace(metrics, organ_id=organ_id)  # one name from here on, in the fingerprint too
    cycle = (evaluated_at.strip() or None) if type(evaluated_at) is str else None
    adapter = _StoreAdapter(ledger)
    inputs = _sha256_json({f.name: _safe_str(getattr(metrics, f.name))
                           for f in fields(metrics) if f.name not in _DERIVED_METRICS})
    done = [e for e in adapter.events(organ_id=organ_id, evaluated_at=cycle)
            if e["type"] == "metabolism.evaluated"] if cycle is not None else []
    if any(e["inputs_sha256"] != inputs for e in done):
        raise MetabolismError(
            f"cycle {cycle!r} of {organ_id!r} was already evaluated with other figures; "
            "a new cycle needs its own evaluated_at"
        )
    if done and not metrics.founder_stop_active:
        # A cycle is decided once. Deciding it again under today's debts would rewrite the past. Only
        # an organ that has ended since gets no old decision back.
        decision = _decision_from_record(done[0])
        if (decision.state == MetabolicState.APOPTOSIS
                or _recorded_cycle(adapter, organ_id)[0] != MetabolicState.APOPTOSIS):
            return decision

    claimed = _parse_state(metrics.current_state) if metrics.current_state is not None else None
    state, counters = _recorded_cycle(adapter, organ_id, before_evaluated_at=cycle)
    healthy = metrics.consecutive_healthy_cycles
    updates: dict[str, Any] = {}
    unproven_start = False
    if state is not None:
        better_healthy = counters.get("consecutive_healthy_cycles", 0)
        if not by_treasury and claimed is not None and _STATE_ORDER.index(claimed) > _STATE_ORDER.index(state):
            state, better_healthy = claimed, 0
        if type(healthy) is int and healthy >= 0:
            updates["consecutive_healthy_cycles"] = better_healthy
        for name in ("consecutive_deficit_cycles", "consecutive_redesign_failures"):
            stated = getattr(metrics, name)
            if by_treasury and name == "consecutive_deficit_cycles":
                updates[name] = counters.get(name, 0)
            elif type(stated) is int and stated >= 0:
                updates[name] = max(stated, counters.get(name, 0))
    elif by_treasury:
        # Never seen here: a claim to be thriving or recovering has no record behind it.
        state = MetabolicState.CONSERVING if claimed in (None, MetabolicState.THRIVING) else claimed
        if type(healthy) is int:
            updates["consecutive_healthy_cycles"] = min(0, healthy)
    else:
        state = claimed or MetabolicState.CONSERVING
        unproven_start = state == MetabolicState.THRIVING or any((
            healthy, metrics.consecutive_deficit_cycles, metrics.consecutive_redesign_failures))
    updates["current_state"] = state
    if by_treasury and type(metrics.open_debts) is int:
        updates["open_debts"] = max(metrics.open_debts, treasury_debts)

    decision = _evaluate(replace(metrics, **updates))
    if metrics.founder_stop_active or decision.previous_state == MetabolicState.APOPTOSIS:
        return decision  # a stopped or ended organ did not live through a cycle
    if unproven_start:
        return decision  # a cycle that began from an unsupported claim is not recorded as evaluated
    event = {
        "organ_id": organ_id,
        "previous_state": decision.previous_state.value,
        "state": decision.state.value,
        "reason": decision.reason,
        "next_counters": decision.next_counters,
        "inputs_sha256": inputs,
        "decision": decision.to_dict(),
    }
    if cycle is not None:
        event["evaluated_at"] = cycle
    adapter.emit("metabolism.evaluated", event, idempotent=cycle is not None)
    return decision


def _evaluate_cycle(
    metrics: OrganMetrics,
    *,
    ledger: Any,
    policy: MetabolicPolicy | None,
    policy_path: str,
    evaluated_at: str | None,
) -> MetabolicDecision:
    """The state machine: one cycle from exactly the state and counters in ``metrics``."""
    if not isinstance(metrics, OrganMetrics):
        raise MetabolismError(f"metrics must be OrganMetrics, got {type(metrics).__name__}")

    if ledger is not None:
        # Validate store interface early so refusals fail deterministically.
        _StoreAdapter(ledger)

    # Check sovereign invariant BEFORE pre-validating inputs so bypass attempts
    # always log metabolism.refusal and raise SovereignInvariantError.
    _enforce_sovereign_invariant(
        "evaluate_organ",
        ledger=ledger,
        organ_id=metrics.organ_id,
        current_state=metrics.current_state,
        bypass_gate=metrics.bypass_gate,
        ignore_stop=metrics.ignore_stop,
        override_refusal=metrics.override_refusal,
        evaluated_at=evaluated_at,
    )

    with _decimal_ctx():
        organ_id = _require_non_blank_str(metrics.organ_id, field_name="organ_id")
        recorded_state = _recorded_cycle(_StoreAdapter(ledger), organ_id)[0] if ledger is not None else None
        if recorded_state == MetabolicState.APOPTOSIS:
            current_state = MetabolicState.APOPTOSIS  # terminal, whatever the caller claims
        elif metrics.current_state is None:
            current_state = recorded_state or MetabolicState.CONSERVING
        else:
            current_state = _parse_state(metrics.current_state)
        eval_ts = _require_non_blank_str(evaluated_at, field_name="evaluated_at") if evaluated_at is not None else None

        pol = _resolve_policy(policy, policy_path)
        settled_revenue = _parse_decimal(
            metrics.settled_revenue_usd,
            field_name="settled_revenue_usd",
            allow_negative=True,
        )
        burn = _parse_decimal(metrics.burn_usd, field_name="burn_usd", allow_negative=False)
        budget_cap = _parse_decimal(metrics.budget_cap_usd, field_name="budget_cap_usd", allow_negative=False)
        runway = _parse_decimal(metrics.runway_months, field_name="runway_months", allow_negative=False)
        ext_spend_req = _parse_decimal(
            metrics.external_spend_requested_usd,
            field_name="external_spend_requested_usd",
            allow_negative=False,
        )

        healthy_count = _require_non_neg_int(metrics.consecutive_healthy_cycles, field_name="consecutive_healthy_cycles")
        deficit_count = _require_non_neg_int(metrics.consecutive_deficit_cycles, field_name="consecutive_deficit_cycles")
        redesign_failures = _require_non_neg_int(
            metrics.consecutive_redesign_failures,
            field_name="consecutive_redesign_failures",
        )
        open_debts = _require_non_neg_int(metrics.open_debts, field_name="open_debts")
        trust_floor_broken = _require_bool(metrics.trust_floor_broken, field_name="trust_floor_broken")
        payment_proven = _require_bool(metrics.payment_proven, field_name="payment_proven")
        is_shared_rd = _require_bool(metrics.is_shared_rd_organ, field_name="is_shared_rd_organ") or (
            organ_id in pol.shared_rd_organs
        )
        founder_stop_active = _require_bool(metrics.founder_stop_active, field_name="founder_stop_active")

        recorded: list[dict[str, Any]] = []
        emitted: list[str] = []

        def _record(kind: str, body: dict[str, Any]) -> None:
            if eval_ts is not None:
                body["evaluated_at"] = eval_ts
            evt = _emit_if_store(ledger, kind, body, idempotent=(eval_ts is not None))
            if evt is not None:
                recorded.append(evt)

        base_counters = {
            "consecutive_healthy_cycles": healthy_count,
            "consecutive_deficit_cycles": deficit_count,
            "consecutive_redesign_failures": redesign_failures,
        }

        if founder_stop_active:
            emitted.append("FOUNDER_STOP_HONORED")
            _record(
                "metabolism.stop_honored",
                {
                    "organ_id": organ_id,
                    "action": "evaluate_organ",
                    "state": current_state.value,
                    "spend_cap_usd": "0.00",
                    "is_shared_rd_organ": is_shared_rd,
                },
            )
            return MetabolicDecision(
                organ_id=organ_id,
                previous_state=current_state,
                state=current_state,
                reason="founder_stop_active: spend frozen to $0.00 without converting pause into APOPTOSIS",
                spend_cap_usd=ZERO,
                discretionary_spend_frozen=True,
                model_route="stopped",
                model_tier_cap="none",
                allow_expansion=False,
                allow_spawn_child_cell=False,
                telemetry_only=True,
                requires_redesign=(current_state == MetabolicState.HIBERNATING),
                preserve_survival_obligations=True,
                emitted_events=tuple(emitted),
                next_counters=base_counters,
                ledger_events_recorded=tuple(recorded),
                recommend_archive_and_harvest=(current_state == MetabolicState.APOPTOSIS),
                recommended_models=(),
                external_spend_ceiling_usd=ZERO,
                external_spend_denied=ext_spend_req > ZERO,
            )

        if current_state == MetabolicState.APOPTOSIS:
            return MetabolicDecision(
                organ_id=organ_id,
                previous_state=MetabolicState.APOPTOSIS,
                state=MetabolicState.APOPTOSIS,
                reason="terminal APOPTOSIS state never resurrects automatically",
                spend_cap_usd=ZERO,
                discretionary_spend_frozen=True,
                model_route="stopped",
                model_tier_cap="none",
                allow_expansion=False,
                allow_spawn_child_cell=False,
                telemetry_only=True,
                requires_redesign=False,
                preserve_survival_obligations=True,
                emitted_events=(),
                next_counters=base_counters,
                ledger_events_recorded=(),
                recommend_archive_and_harvest=True,
                recommended_models=(),
                external_spend_ceiling_usd=ZERO,
                external_spend_denied=ext_spend_req > ZERO,
            )

        cap_ok_for_healthy = (burn == ZERO) if budget_cap == ZERO else (burn <= budget_cap)
        cap_exceeded = (budget_cap == ZERO and burn > ZERO) or (budget_cap > ZERO and burn > budget_cap)
        cap_near = budget_cap > ZERO and burn >= budget_cap * pol.conserving_burn_ratio
        if burn == ZERO:
            healthy = (
                settled_revenue > ZERO
                and runway >= pol.reserve_target_months
                and not trust_floor_broken
                and open_debts == 0
            )
            deficit_pressure = settled_revenue < ZERO or runway < pol.reserve_floor_months
            idle_zero_burn = settled_revenue == ZERO
            marginal_band = False
        else:
            margin_threshold = burn * pol.thriving_margin_ratio
            healthy = (
                settled_revenue > ZERO
                and settled_revenue >= margin_threshold
                and runway >= pol.reserve_target_months
                and not trust_floor_broken
                and open_debts == 0
                and cap_ok_for_healthy
            )
            # Separate soft budget-cap utilization from true economic/runway deficit
            # so profitable organs operating at 85%-100% of their budget cap never hibernate.
            deficit_pressure = (
                settled_revenue < burn
                or settled_revenue <= ZERO
                or runway < pol.reserve_floor_months
            )
            idle_zero_burn = False
            marginal_band = settled_revenue >= burn and settled_revenue < margin_threshold

        next_state = current_state
        next_healthy = healthy_count
        next_deficit = deficit_count
        next_redesign = redesign_failures
        reason = "steady_state"
        recommend_harvest = False

        if current_state == MetabolicState.THRIVING:
            if deficit_pressure or runway < pol.reserve_target_months or trust_floor_broken or open_debts > 0 or cap_exceeded:
                next_state = MetabolicState.CONSERVING
                next_healthy = 0
                next_deficit = (deficit_count + 1) if deficit_pressure else 0
                next_redesign = 0
                causes: list[str] = []
                if deficit_pressure:
                    causes.append("deficit_pressure")
                if runway < pol.reserve_target_months:
                    causes.append("runway_below_target")
                if trust_floor_broken:
                    causes.append("trust_floor_broken")
                if open_debts > 0:
                    causes.append("open_debts")
                if cap_exceeded and not causes:
                    reason = "budget_cap_exceeded"
                else:
                    if cap_exceeded:
                        causes.append("budget_cap_exceeded")
                    reason = "downgraded_to_conserving:" + ",".join(causes)
            elif idle_zero_burn:
                next_healthy = 0
                next_deficit = 0
                next_redesign = 0
                reason = "idle_zero_burn"
            elif marginal_band:
                next_state = MetabolicState.CONSERVING
                next_healthy = 0
                next_deficit = 0
                next_redesign = 0
                reason = "insufficient_margin"
            else:
                next_healthy = healthy_count + 1
                next_deficit = 0
                next_redesign = 0
                reason = "thriving_near_budget_cap" if cap_near else "thriving_healthy"

        elif current_state == MetabolicState.CONSERVING:
            if deficit_pressure and (deficit_count + 1) >= pol.hibernation_kill_window_cycles:
                next_state = MetabolicState.HIBERNATING
                next_healthy = 0
                next_deficit = deficit_count + 1
                reason = f"hibernation_kill_window_reached:{next_deficit}/{pol.hibernation_kill_window_cycles}"
            elif healthy and (healthy_count + 1) >= pol.recovery_hysteresis_cycles:
                next_state = MetabolicState.THRIVING
                next_healthy = 0
                next_deficit = 0
                next_redesign = 0
                reason = f"recovered_to_thriving:{healthy_count + 1}/{pol.recovery_hysteresis_cycles}"
            else:
                next_healthy = (healthy_count + 1) if healthy else 0
                # One cycle without a deficit works off one deficit, not all of them: resetting to
                # zero let an organ lose money forever by breaking even every third cycle.
                # Still open: a deficit every other cycle never fills the window, however large the loss.
                next_deficit = (deficit_count + 1) if deficit_pressure else max(0, deficit_count - 1)
                if cap_exceeded and not deficit_pressure:
                    reason = "budget_cap_exceeded"
                elif marginal_band and not deficit_pressure:
                    reason = "insufficient_margin"
                else:
                    reason = "conserving_local_only"

        elif current_state == MetabolicState.HIBERNATING:
            # Recovery first: an organ that has just recovered is not ended by old redesign failures.
            if healthy and (healthy_count + 1) >= pol.recovery_hysteresis_cycles:
                next_state = MetabolicState.CONSERVING
                next_healthy = 0
                next_deficit = 0
                next_redesign = 0
                reason = f"recovered_one_step_to_conserving:{healthy_count + 1}/{pol.recovery_hysteresis_cycles}"
            elif redesign_failures >= pol.apoptosis_redesign_window_cycles:
                next_state = MetabolicState.APOPTOSIS
                recommend_harvest = True
                reason = f"apoptosis_redesign_window_exhausted:{redesign_failures}/{pol.apoptosis_redesign_window_cycles}"
            else:
                next_healthy = (healthy_count + 1) if healthy else 0
                next_deficit = (deficit_count + 1) if deficit_pressure else 0
                reason = "hibernating_telemetry_only"

        next_counters = {
            "consecutive_healthy_cycles": next_healthy,
            "consecutive_deficit_cycles": next_deficit,
            "consecutive_redesign_failures": next_redesign,
        }

        recommended_models: tuple[str, ...] = ()
        if next_state == MetabolicState.THRIVING:
            spend_cap = budget_cap
            discretionary_frozen = False
            model_route = "frontier_allowed"
            model_tier_cap = "frontier"
            # allocation-policy.yaml: venture_scaling_before_payment_proof: prohibited
            can_scale = payment_proven and not idle_zero_burn
            allow_expansion = can_scale
            allow_spawn_child_cell = can_scale
            telemetry_only = False
            requires_redesign = False
        elif next_state == MetabolicState.CONSERVING:
            if budget_cap == ZERO:
                spend_cap = ZERO
            elif burn == ZERO:
                spend_cap = ZERO if deficit_pressure else budget_cap
            else:
                spend_cap = min(budget_cap, burn)
            discretionary_frozen = True
            model_route = "local_only"
            model_tier_cap = "small_local"
            recommended_models = pol.local_model_fallback
            allow_expansion = False
            allow_spawn_child_cell = False
            telemetry_only = False
            requires_redesign = False
        elif next_state == MetabolicState.HIBERNATING:
            spend_cap = ZERO
            discretionary_frozen = True
            model_route = "none_telemetry_only"
            model_tier_cap = "none"
            allow_expansion = False
            allow_spawn_child_cell = False
            telemetry_only = True
            requires_redesign = True
        else:  # APOPTOSIS
            spend_cap = ZERO
            discretionary_frozen = True
            model_route = "stopped"
            model_tier_cap = "none"
            allow_expansion = False
            allow_spawn_child_cell = False
            telemetry_only = True
            requires_redesign = False
            recommend_harvest = True

        if discretionary_frozen or (idle_zero_burn and not payment_proven):
            ext_ceiling = ZERO
        else:
            # The cap covers the whole cycle, so what is already burned is no longer available.
            ext_ceiling = min(ext_spend_req, max(ZERO, spend_cap - burn))
        ext_denied = ext_spend_req > ext_ceiling

        if next_state != current_state:
            _record(
                "metabolism.state_changed",
                {
                    "organ_id": organ_id,
                    "previous_state": current_state.value,
                    "state": next_state.value,
                    "reason": reason,
                    "settled_revenue_usd": _fmt_dec(settled_revenue),
                    "burn_usd": _fmt_dec(burn),
                    "runway_months": _fmt_dec(runway),
                    "spend_cap_usd": _fmt_dec(spend_cap),
                    "model_route": model_route,
                    "is_shared_rd_organ": is_shared_rd,
                    "next_counters": next_counters,
                },
            )

        if next_state == MetabolicState.HIBERNATING and (
            current_state != MetabolicState.HIBERNATING or deficit_pressure
        ):
            emitted.append("METABOLIC_DEFICIT")
            _record(
                "metabolism.deficit",
                {
                    "signal": "METABOLIC_DEFICIT",
                    "organ_id": organ_id,
                    "previous_state": current_state.value,
                    "state": next_state.value,
                    "reason": reason,
                    "settled_revenue_usd": _fmt_dec(settled_revenue),
                    "burn_usd": _fmt_dec(burn),
                    "runway_months": _fmt_dec(runway),
                    "consecutive_deficit_cycles": next_deficit,
                    "is_shared_rd_organ": is_shared_rd,
                },
            )

        return MetabolicDecision(
            organ_id=organ_id,
            previous_state=current_state,
            state=next_state,
            reason=reason,
            spend_cap_usd=spend_cap,
            discretionary_spend_frozen=discretionary_frozen,
            model_route=model_route,
            model_tier_cap=model_tier_cap,
            allow_expansion=allow_expansion,
            allow_spawn_child_cell=allow_spawn_child_cell,
            telemetry_only=telemetry_only,
            requires_redesign=requires_redesign,
            preserve_survival_obligations=True,
            emitted_events=tuple(emitted),
            next_counters=next_counters,
            ledger_events_recorded=tuple(recorded),
            recommend_archive_and_harvest=recommend_harvest,
            recommended_models=recommended_models,
            external_spend_ceiling_usd=ext_ceiling,
            external_spend_denied=ext_denied,
        )


# ---------------------------------------------------------------------------
# Terminal APOPTOSIS archive & mechanism harvest manifest
# ---------------------------------------------------------------------------

def _normalize_items(items: Sequence[Any], *, field_name: str) -> list[Any]:
    if isinstance(items, (str, bytes, Mapping)) or not isinstance(items, Sequence):
        raise MetabolismError(f"{field_name} must be a sequence, not {type(items).__name__}")
    normalized: list[Any] = []
    for item in items:
        canonical = json.loads(_strict_json(item))
        normalized.append(canonical)
    return normalized


def _merge_unique_items(first: Sequence[Any], second: Sequence[Any]) -> list[Any]:
    merged: list[Any] = []
    seen: set[str] = set()
    for item in list(first) + list(second):
        digest = _sha256_json(item)
        if digest not in seen:
            seen.add(digest)
            merged.append(copy.deepcopy(item))
    return merged


def archive_and_harvest(
    organ_id: str,
    *,
    ledger: Any,
    reason: str,
    open_obligations: Sequence[Any] = (),
    harvest_mechanisms: Sequence[Any] = (),
    surviving_mechanisms: Sequence[Any] = (),
    negative_results: Sequence[Any] = (),
    source_commits: Sequence[str] = (),
    sealed_by: str = "capital.metabolism",
    archived_at: str | None = None,
    bypass_gate: bool = False,
    ignore_stop: bool = False,
    override_refusal: bool = False,
    founder_stop_active: bool = False,
) -> HarvestManifest:
    """Propose ending an organ, with a zero-deletion harvest manifest.

    Only a ``metabolism.archive_proposed`` event is recorded. Ending an organ is the founder's
    decision, and the kernel's verifier of his signed decisions lives in ``greg``, which this package
    may not import; so nothing here can check an approval, and nothing here seals. The same proposal
    is recorded once. ``sealed_by`` names who proposes.
    """
    adapter = _StoreAdapter(ledger) if ledger is not None else None

    # Check sovereign invariant BEFORE checking ledger is None or pre-validating inputs
    # so bypass attempts always log metabolism.refusal (when ledger is provided) and
    # raise SovereignInvariantError.
    _enforce_sovereign_invariant(
        "archive_and_harvest",
        ledger=ledger,
        organ_id=organ_id,
        current_state=MetabolicState.APOPTOSIS.value,
        bypass_gate=bypass_gate,
        ignore_stop=ignore_stop,
        override_refusal=override_refusal,
        evaluated_at=archived_at,
    )

    if adapter is None:
        raise MetabolismError("archive_and_harvest requires a durable ledger or journal")

    clean_organ = _require_non_blank_str(organ_id, field_name="organ_id")
    clean_reason = _require_non_blank_str(reason, field_name="reason")
    clean_sealed_by = _require_non_blank_str(sealed_by, field_name="sealed_by")
    clean_archived_at = _require_non_blank_str(archived_at, field_name="archived_at") if archived_at is not None else None

    obligations_list = _normalize_items(open_obligations, field_name="open_obligations")
    harvest_list = _normalize_items(harvest_mechanisms, field_name="harvest_mechanisms")
    surviving_list = _normalize_items(surviving_mechanisms, field_name="surviving_mechanisms")
    merged_mechanisms = _merge_unique_items(harvest_list, surviving_list)
    negative_list = _normalize_items(negative_results, field_name="negative_results")
    if isinstance(source_commits, (str, bytes, Mapping)) or not isinstance(source_commits, Sequence):
        raise MetabolismError(f"source_commits must be a sequence of strings, not {type(source_commits).__name__}")
    commits_list = [_require_non_blank_str(c, field_name="source_commits") for c in source_commits]

    chain_status = adapter.verify_chain()
    chain_verified: bool | None = None
    if chain_status is not None:
        ok, detail = chain_status
        if not ok:
            raise MetabolismError(
                f"cannot archive organ {clean_organ!r}: ledger chain verification failed: {detail}"
            )
        chain_verified = True

    if _require_bool(founder_stop_active, field_name="founder_stop_active"):
        stop_payload = {"organ_id": clean_organ, "action": "archive_and_harvest"}
        if clean_archived_at is not None:
            stop_payload["evaluated_at"] = clean_archived_at
        adapter.emit("metabolism.stop_honored", stop_payload, idempotent=clean_archived_at is not None)
        raise MetabolismError(f"cannot archive organ {clean_organ!r}: a founder STOP is active")

    # The request names this content and no other: change one obligation and it is a new request.
    scope = {
        "organ_id": clean_organ,
        "reason": clean_reason,
        "open_obligations": obligations_list,
        "harvest_mechanisms": merged_mechanisms,
        "negative_results": negative_list,
        "source_commits": commits_list,
    }
    request_id = f"organ-archive-{_sha256_json(scope)}"
    pending = ["founder_approval_missing"]
    if _recorded_cycle(adapter, clean_organ)[0] != MetabolicState.APOPTOSIS:
        pending.insert(0, "ledger_does_not_show_apoptosis")

    body = {
        "organ_id": clean_organ,
        "sealed_at_utc": "",  # nothing is sealed, so nothing below is attested
        "reason": clean_reason,
        "ledger_seal_hash": None,
        "ledger_head_before_seal": None,
        "chain_verified": chain_verified,
        "open_obligations": obligations_list,
        "harvest_mechanisms": merged_mechanisms,
        "surviving_mechanisms": copy.deepcopy(merged_mechanisms),
        "negative_results": negative_list,
        "source_commits": commits_list,
        "negative_evidence_preserved": False,
        "zero_deletion_attested": False,
        "final_state": ARCHIVE_PROPOSED,
        "approval_request_id": request_id,
        "pending": pending,
    }
    manifest_sha256 = _sha256_json(body)
    manifest = HarvestManifest(
        manifest_id=f"proposal-{manifest_sha256[:16]}", manifest_sha256=manifest_sha256, **body,
    )
    adapter.emit("metabolism.archive_proposed", {**manifest.to_dict(), "proposed_by": clean_sealed_by}, idempotent=True)
    return manifest


# ---------------------------------------------------------------------------
# 7-tier regenerative waterfall allocator (exact Decimal conservation)
# ---------------------------------------------------------------------------

def _split_shared_rd(
    amount_usd: Decimal,
    organs: tuple[str, ...],
    weights: Mapping[str, Any] | None,
) -> dict[str, Decimal]:
    if not organs:
        return {}
    with _decimal_ctx():
        if weights is None:
            resolved_weights = {organ: Decimal(1) for organ in organs}
        else:
            weights_snap = _snapshot_mapping(weights, field_name="shared_rd_weights")
            if any(type(k) is not str for k in weights_snap):
                raise MetabolismError(
                    f"shared_rd_weights keys must be strings, got {sorted(weights_snap, key=_safe_sort_key)!r}"
                )
            unknown = sorted(set(weights_snap) - set(organs))
            if unknown:
                raise MetabolismError(f"unknown shared R&D organs in weights: {unknown}")
            resolved_weights = {
                organ: _parse_decimal(
                    weights_snap.get(organ, ZERO),
                    field_name=f"shared_rd_weights[{organ}]",
                    allow_negative=False,
                )
                for organ in organs
            }
        frac_weights = {organ: Fraction(resolved_weights[organ]) for organ in organs}
        total_frac_weight = sum(frac_weights.values(), Fraction(0))
        if total_frac_weight <= 0:
            raise MetabolismError("shared_rd_weights must sum to a positive value")

        rounded_amount = _quantize_cents(amount_usd)
        total_cents = int((rounded_amount * 100).to_integral_exact())
        if total_cents == 0:
            return {organ: ZERO for organ in organs}

        alloc_cents: dict[str, int] = {}
        remainders: list[tuple[Fraction, str]] = []
        for organ in organs:
            exact_cents = Fraction(total_cents) * frac_weights[organ] / total_frac_weight
            floor_cents = exact_cents.numerator // exact_cents.denominator
            alloc_cents[organ] = floor_cents
            remainders.append((exact_cents - floor_cents, organ))

        leftover = total_cents - sum(alloc_cents.values())
        # Largest fractional remainder first, deterministic alphabetical organ name tie-break.
        remainders.sort(key=lambda pair: (-pair[0], pair[1]))
        for idx in range(leftover):
            alloc_cents[remainders[idx][1]] += 1

        result = {organ: (Decimal(alloc_cents[organ]) * CENT).quantize(CENT) for organ in organs}
        if sum(result.values(), ZERO) != rounded_amount:
            raise MetabolismError("shared R&D split violated exact cent conservation")
        return result


def _emit_allocation_events(
    ledger: Any,
    result: RegenerativeAllocationResult,
    *,
    policy_version: str,
    founder_stop_active: bool,
    evaluated_at: str | None = None,
    surplus_id: str | None = None,
) -> None:
    """Emit durable stop/shortfall/allocation events for a single computed result."""
    if ledger is None:
        return
    idempotent = evaluated_at is not None or surplus_id is not None
    if founder_stop_active:
        stop_payload: dict[str, Any] = {
            "organ_id": "treasury",
            "action": "allocate_regenerative",
            "surplus_usd": _fmt_dec(result.surplus_usd),
            "unallocated_usd": _fmt_dec(result.unallocated_usd),
            "held_tiers": dict(result.held_tiers),
        }
        if evaluated_at is not None:
            stop_payload["evaluated_at"] = evaluated_at
        if surplus_id is not None:
            stop_payload["surplus_id"] = surplus_id
        _emit_if_store(ledger, "metabolism.stop_honored", stop_payload, idempotent=idempotent)
        return

    if result.stopped_at is not None:
        stopped_payload: dict[str, Any] = {
            "stopped_at": result.stopped_at,
            "shortfall_usd": _fmt_cents(result.shortfall_usd),
            "unfunded_below": list(result.unfunded_below),
            "held_tiers": dict(result.held_tiers),
        }
        if evaluated_at is not None:
            stopped_payload["evaluated_at"] = evaluated_at
        if surplus_id is not None:
            stopped_payload["surplus_id"] = surplus_id
        _emit_if_store(ledger, "metabolism.waterfall_stopped", stopped_payload, idempotent=idempotent)

    alloc_payload: dict[str, Any] = {
        "policy_version": policy_version,
        "surplus_usd": _fmt_dec(result.surplus_usd),
        "allocated": {k: _fmt_cents(v) for k, v in result.allocated.items()},
        "unallocated_usd": _fmt_dec(result.unallocated_usd),
        "held_tiers": dict(result.held_tiers),
        "stopped_at": result.stopped_at,
        "shared_rd_distribution": {k: _fmt_cents(v) for k, v in result.shared_rd_distribution.items()},
    }
    if evaluated_at is not None:
        alloc_payload["evaluated_at"] = evaluated_at
    if surplus_id is not None:
        alloc_payload["surplus_id"] = surplus_id
    _emit_if_store(ledger, "metabolism.waterfall_allocated", alloc_payload, idempotent=idempotent)


def allocate_regenerative(
    surplus_usd: Decimal | str | float,
    obligations: Mapping[str, Any] | None = None,
    *,
    requirements: Mapping[str, Any] | None = None,
    ledger: Any = None,
    policy: MetabolicPolicy | None = None,
    policy_path: str = POLICY_FILE,
    reserve_months: Decimal | str | float | None = None,
    open_debts: int = 0,
    trust_floor_broken: bool = False,
    payment_proven: bool = False,
    shared_rd_weights: Mapping[str, Any] | None = None,
    bypass_gate: bool = False,
    ignore_stop: bool = False,
    override_refusal: bool = False,
    founder_stop_active: bool = False,
    evaluated_at: str | None = None,
) -> RegenerativeAllocationResult:
    """Allocate surplus strictly down regenerative_waterfall_v2 with exact Decimal conservation.

    Defaults ``payment_proven=False`` (fail-closed) matching allocation-policy.yaml:37.
    On both policy-hold and shortfall stops, all downstream requested tiers are listed
    in ``unfunded_below`` and mapped in ``held_tiers`` (with the tier's own hold reason
    if it also trips a policy hold, or ``blocked_by_upstream_tier:<tier>`` otherwise).
    """
    if ledger is not None:
        _StoreAdapter(ledger)

    # Check sovereign invariant BEFORE pre-validating inputs so bypass attempts
    # always log metabolism.refusal and raise SovereignInvariantError.
    _enforce_sovereign_invariant(
        "allocate_regenerative",
        ledger=ledger,
        organ_id="treasury",
        current_state=None,
        bypass_gate=bypass_gate,
        ignore_stop=ignore_stop,
        override_refusal=override_refusal,
        evaluated_at=evaluated_at,
    )

    with _decimal_ctx():
        eval_ts = _require_non_blank_str(evaluated_at, field_name="evaluated_at") if evaluated_at is not None else None

        if obligations is not None and requirements is not None:
            raise MetabolismError("pass either obligations or requirements, not both")
        raw_reqs = (
            _snapshot_mapping(obligations, field_name="obligations/requirements")
            if obligations is not None
            else (
                _snapshot_mapping(requirements, field_name="obligations/requirements")
                if requirements is not None
                else {}
            )
        )
        snap_weights = (
            _snapshot_mapping(shared_rd_weights, field_name="shared_rd_weights")
            if shared_rd_weights is not None
            else None
        )

        pol = _resolve_policy(policy, policy_path)
        surplus = _parse_decimal(surplus_usd, field_name="surplus_usd", allow_negative=False)
        debts_count = _require_non_neg_int(open_debts, field_name="open_debts")
        trust_broken = _require_bool(trust_floor_broken, field_name="trust_floor_broken")
        paid_proven = _require_bool(payment_proven, field_name="payment_proven")
        stop_active = _require_bool(founder_stop_active, field_name="founder_stop_active")
        reserves: Decimal | None = None
        if reserve_months is not None:
            reserves = _parse_decimal(reserve_months, field_name="reserve_months", allow_negative=False)

        if any(type(k) is not str for k in raw_reqs):
            raise MetabolismError(
                f"obligations/requirements keys must be strings, got {sorted(raw_reqs, key=_safe_sort_key)!r}"
            )
        valid_tiers = set(pol.tier_names)
        unknown = sorted(set(raw_reqs) - valid_tiers)
        if unknown:
            raise MetabolismError(
                f"unknown regenerative waterfall tiers: {unknown}; valid tiers are {list(pol.tier_names)}"
            )

        parsed_reqs: dict[str, Decimal] = {
            tier.name: _parse_cent_requirement(raw_reqs.get(tier.name, ZERO), field_name=f"requirements[{tier.name}]")
            for tier in pol.tiers
        }

        # Resolve the shared R&D tier dynamically from policy metadata so custom
        # tier names keep distributing funds across shared_rd_organs.
        rd_tier = next((t for t in pol.tiers if t.shared_organs), None)
        if rd_tier is None:
            raise MetabolismError("policy defines no tier carrying shared_organs")
        rd_organs = rd_tier.shared_organs
        _split_shared_rd(ZERO, rd_organs, snap_weights)

        if stop_active:
            held = {t.name: "founder_stop_active" for t in pol.tiers if parsed_reqs[t.name] > ZERO}
            requested_names = [t.name for t in pol.tiers if parsed_reqs[t.name] > ZERO]
            stop_result = RegenerativeAllocationResult(
                surplus_usd=surplus,
                allocated={},
                unallocated_usd=surplus,
                stopped_at=requested_names[0] if requested_names else None,
                shortfall_usd=parsed_reqs[requested_names[0]] if requested_names else ZERO,
                held_tiers=held,
                unfunded_below=requested_names[1:] if len(requested_names) > 1 else [],
                shared_rd_distribution={organ: ZERO for organ in rd_organs},
            )
            _emit_allocation_events(
                ledger,
                stop_result,
                policy_version=pol.version,
                founder_stop_active=True,
                evaluated_at=eval_ts,
            )
            return stop_result

        allocated: dict[str, Decimal] = {}
        held_tiers: dict[str, str] = {}
        unfunded_below: list[str] = []
        remaining = surplus
        stopped_at: str | None = None
        shortfall = ZERO

        def _hold_reason(tier: WaterfallTier) -> str | None:
            if reserves is not None and reserves < pol.reserve_floor_months and tier.halted_below_reserve_floor:
                return "reserve_floor_breached"
            if trust_broken and tier.requires_clean_trust_floor:
                return "trust_floor_broken"
            if debts_count > 0 and tier.blocked_by_debt:
                return "open_regenerative_debt"
            if not paid_proven and tier.requires_payment_proof:
                return "payment_proof_missing"
            # An unmeasured reserve is not a full one: tiers behind the reserve floor wait for a number.
            if reserves is None and tier.halted_below_reserve_floor:
                return "reserve_months_unknown"
            return None

        for idx, tier in enumerate(pol.tiers):
            need = parsed_reqs[tier.name]
            if need == ZERO:
                continue

            reason = _hold_reason(tier)
            if reason is not None:
                held_tiers[tier.name] = reason
                stopped_at = tier.name
                shortfall = need
                for later in pol.tiers[idx + 1:]:
                    if parsed_reqs[later.name] > ZERO:
                        later_reason = _hold_reason(later)
                        unfunded_below.append(later.name)
                        held_tiers[later.name] = (
                            later_reason if later_reason is not None else f"blocked_by_upstream_tier:{tier.name}"
                        )
                break

            available_cents = _quantize_cents(remaining)
            funded = min(need, available_cents)
            if funded > ZERO:
                allocated[tier.name] = funded
                remaining = remaining - funded

            if funded < need:
                stopped_at = tier.name
                shortfall = need - funded
                for later in pol.tiers[idx + 1:]:
                    if parsed_reqs[later.name] > ZERO:
                        later_reason = _hold_reason(later)
                        unfunded_below.append(later.name)
                        held_tiers[later.name] = (
                            later_reason if later_reason is not None else f"blocked_by_upstream_tier:{tier.name}"
                        )
                break

        total_allocated = sum(allocated.values(), ZERO)
        if total_allocated + remaining != surplus:
            raise MetabolismError(
                f"conservation invariant violated: allocated={total_allocated} + remaining={remaining} != surplus={surplus}"
            )

        rd_amount = allocated.get(rd_tier.name, ZERO)
        shared_rd_distribution = _split_shared_rd(rd_amount, rd_organs, snap_weights)
        if sum(shared_rd_distribution.values(), ZERO) != _quantize_cents(rd_amount):
            raise MetabolismError("shared R&D split violated exact cent conservation")

        result = RegenerativeAllocationResult(
            surplus_usd=surplus,
            allocated=allocated,
            unallocated_usd=remaining,
            stopped_at=stopped_at,
            shortfall_usd=shortfall,
            held_tiers=held_tiers,
            unfunded_below=unfunded_below,
            shared_rd_distribution=shared_rd_distribution,
        )
        _emit_allocation_events(
            ledger,
            result,
            policy_version=pol.version,
            founder_stop_active=False,
            evaluated_at=eval_ts,
        )
        return result
