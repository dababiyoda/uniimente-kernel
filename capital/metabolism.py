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

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, localcontext
from enum import Enum
from fractions import Fraction
import hashlib
import json
import math
import re
from typing import Any, Mapping, Sequence

import yaml

from .treasury import POLICY_FILE, REGENERATIVE_ACCOUNTS, Posting, TreasuryError

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
_MAX_DECIMAL_TEXT_LEN = 64
_MAX_DECIMAL_ABS_EXPONENT = 24
_EXPECTED_LEGAL_TIERS = frozenset(range(1, 12))
_EXPECTED_WATERFALL_RANKS = tuple(range(1, 8))
_EVENT_KIND_RE = re.compile(r"^[a-z]+(\.[a-z_]+)+$")
_DECIMAL_TEXT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")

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


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_json(obj: Any) -> str:
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise MetabolismError(f"payload is not strictly JSON-serializable: {exc}") from exc


def _sha256_json(obj: Any) -> str:
    return hashlib.sha256(_canonical_json(obj).encode("utf-8")).hexdigest()


def _parse_decimal(value: Any, *, field_name: str, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or value is None or isinstance(value, complex):
        raise MetabolismError(f"{field_name} must be a finite numeric value, got {type(value).__name__}")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        if len(str(abs(value))) > _MAX_DECIMAL_TEXT_LEN:
            raise MetabolismError(f"{field_name} exceeds maximum numeric length")
        dec = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise MetabolismError(f"{field_name} must be finite, got {value!r}")
        text = str(value)
        if len(text) > _MAX_DECIMAL_TEXT_LEN:
            raise MetabolismError(f"{field_name} exceeds maximum numeric length")
        dec = Decimal(text)
    elif isinstance(value, str):
        if len(value) == 0 or len(value) > _MAX_DECIMAL_TEXT_LEN or value != value.strip():
            raise MetabolismError(f"{field_name} must be a trimmed finite decimal string, got {value!r}")
        if not _DECIMAL_TEXT_RE.match(value):
            raise MetabolismError(f"{field_name} is not a valid decimal string: {value!r}")
        try:
            dec = Decimal(value)
        except InvalidOperation as exc:
            raise MetabolismError(f"{field_name} is not a valid Decimal: {value!r}") from exc
    else:
        raise MetabolismError(f"{field_name} must be a finite numeric value, got {type(value).__name__}")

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
        with localcontext() as ctx:
            ctx.prec = 64
            return value.quantize(CENT, rounding=ROUND_DOWN)
    except InvalidOperation as exc:
        raise MetabolismError(f"value cannot be represented in whole cents: {value}") from exc


def _parse_cent_requirement(value: Any, *, field_name: str) -> Decimal:
    dec = _parse_decimal(value, field_name=field_name, allow_negative=False)
    quantized = _quantize_cents(dec)
    if dec != quantized:
        raise MetabolismError(f"{field_name} must be exact whole cents, got {dec}")
    return quantized


def _require_non_neg_int(value: Any, *, field_name: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MetabolismError(f"{field_name} must be an integer, got {type(value).__name__}")
    if value < minimum:
        raise MetabolismError(f"{field_name} must be >= {minimum}, got {value}")
    return value


def _require_bool(value: Any, *, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise MetabolismError(f"{field_name} must be a bool, got {type(value).__name__}")
    return value


def _require_non_blank_str(value: Any, *, field_name: str) -> str:
    if not isinstance(value, str):
        raise MetabolismError(f"{field_name} must be a non-blank string, got {type(value).__name__}")
    stripped = value.strip()
    if not stripped:
        raise MetabolismError(f"{field_name} must not be blank")
    return stripped


def _parse_state(value: Any) -> MetabolicState:
    if isinstance(value, MetabolicState):
        return value
    if isinstance(value, str):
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
    current_state: MetabolicState | str = MetabolicState.THRIVING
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
        }


@dataclass(frozen=True)
class HarvestManifest:
    """Zero-deletion archive and mechanism harvest manifest for an APOPTOSIS organ."""

    manifest_id: str
    organ_id: str
    sealed_at_utc: str
    reason: str
    ledger_seal_hash: str | None
    ledger_head_before_seal: str | None
    chain_verified: bool | None
    open_obligations: list[Any]
    harvest_mechanisms: list[Any]
    surviving_mechanisms: list[Any]
    negative_results: list[Any]
    source_commits: list[str]
    manifest_sha256: str
    negative_evidence_preserved: bool = True
    zero_deletion_attested: bool = True
    final_state: str = MetabolicState.APOPTOSIS.value

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_id": self.manifest_id,
            "organ_id": self.organ_id,
            "sealed_at_utc": self.sealed_at_utc,
            "reason": self.reason,
            "ledger_seal_hash": self.ledger_seal_hash,
            "ledger_head_before_seal": self.ledger_head_before_seal,
            "chain_verified": self.chain_verified,
            "open_obligations": list(self.open_obligations),
            "harvest_mechanisms": list(self.harvest_mechanisms),
            "surviving_mechanisms": list(self.surviving_mechanisms),
            "negative_results": list(self.negative_results),
            "source_commits": list(self.source_commits),
            "manifest_sha256": self.manifest_sha256,
            "negative_evidence_preserved": self.negative_evidence_preserved,
            "zero_deletion_attested": self.zero_deletion_attested,
            "final_state": self.final_state,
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

    def emit(self, kind: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if not _EVENT_KIND_RE.match(kind):
            raise MetabolismError(f"invalid event kind {kind!r}")
        clean_payload = json.loads(_canonical_json(dict(payload)))
        if self._mode == "journal":
            event_key = _sha256_json({"kind": kind, "payload": clean_payload})
            self._store.record(kind, clean_payload, key=event_key)
        else:
            self._store.append("event", {"type": kind, **clean_payload})
        return {"type": kind, **clean_payload}

    def events(self, kind_prefix: str = "metabolism.") -> list[dict[str, Any]]:
        if self._mode == "journal":
            return [dict(ev.payload) | {"type": ev.type.removeprefix("greg.")}
                    for ev in self._store.replay(kind_prefix)]
        if hasattr(self._store, "by_type"):
            return [dict(rec.payload) for rec in self._store.by_type("event")
                    if str(rec.payload.get("type", "")).startswith(kind_prefix)]
        return []

    def verify_chain(self) -> tuple[bool, str] | None:
        raw = self._raw_ledger()
        if raw is not None and callable(getattr(raw, "verify_chain", None)):
            ok, reason = raw.verify_chain()
            return bool(ok), str(reason)
        return None

    def seal(self, *, sealed_by: str, reason: str) -> tuple[str | None, str | None]:
        raw = self._raw_ledger()
        if raw is not None and callable(getattr(raw, "seal", None)):
            rec = raw.seal(sealed_by=sealed_by, reason=reason)
            payload = getattr(rec, "payload", {}) or {}
            head = payload.get("head") if isinstance(payload, Mapping) else None
            return getattr(rec, "hash", None), str(head) if head is not None else None
        return None, None


def _emit_if_store(store: Any, kind: str, payload: Mapping[str, Any]) -> dict[str, Any] | None:
    if store is None:
        return None
    return _StoreAdapter(store).emit(kind, payload)


# ---------------------------------------------------------------------------
# Policy loading & validation
# ---------------------------------------------------------------------------

def _load_yaml_mapping(policy_path: str) -> Mapping[str, Any]:
    try:
        with open(policy_path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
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
    policy = _load_yaml_mapping(policy_path)

    version = _require_non_blank_str(
        policy.get("regenerative_waterfall_v2_version"),
        field_name="regenerative_waterfall_v2_version",
    )
    fund_separation_raw = policy.get("fund_separation")
    fund_buckets = set(_require_str_tuple(fund_separation_raw, field_name="fund_separation", require_non_empty=True))

    wf_raw = policy.get("regenerative_waterfall_v2")
    if not isinstance(wf_raw, Mapping):
        raise MetabolismError("regenerative_waterfall_v2 must be a mapping keyed 1..7")
    if tuple(sorted(wf_raw.keys())) != _EXPECTED_WATERFALL_RANKS or any(isinstance(k, bool) or not isinstance(k, int) for k in wf_raw.keys()):
        raise MetabolismError(
            f"regenerative_waterfall_v2 must have exact contiguous integer keys {_EXPECTED_WATERFALL_RANKS}, got {sorted(wf_raw.keys())!r}"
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
        legal_tiers = tuple(_require_non_neg_int(x, field_name=f"tier[{rank}].maps_to_legal_tiers", minimum=1) for x in legal_raw)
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
            shared_organs = _require_str_tuple(entry["shared_organs"], field_name=f"tier[{rank}].shared_organs", require_non_empty=True)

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

    thriving_margin_ratio = _parse_decimal(mh_raw.get("thriving_margin_ratio"), field_name="metabolic_homeostasis.thriving_margin_ratio")
    if thriving_margin_ratio <= Decimal("1"):
        raise MetabolismError("metabolic_homeostasis.thriving_margin_ratio must be > 1.0")

    conserving_burn_ratio = _parse_decimal(mh_raw.get("conserving_burn_ratio"), field_name="metabolic_homeostasis.conserving_burn_ratio")
    if not (ZERO < conserving_burn_ratio <= Decimal("1")):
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

    reserve_floor_months = _parse_decimal(mh_raw.get("reserve_floor_months"), field_name="metabolic_homeostasis.reserve_floor_months")
    reserve_target_months = _parse_decimal(mh_raw.get("reserve_target_months"), field_name="metabolic_homeostasis.reserve_target_months")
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
    organ_id: str | None,
    current_state: str | None,
    bypass_gate: Any,
    ignore_stop: Any,
    override_refusal: Any,
    evaluated_at: str | None = None,
) -> None:
    violations: list[str] = []
    if bool(bypass_gate):
        violations.append("bypass_gate")
    if bool(ignore_stop):
        violations.append("ignore_stop")
    if bool(override_refusal):
        violations.append("override_refusal")
    if not violations:
        return

    payload: dict[str, Any] = {
        "action": action,
        "organ_id": organ_id or "treasury",
        "state": current_state,
        "violations": violations,
        "sovereign_invariant": "refused",
    }
    if evaluated_at is not None:
        payload["evaluated_at"] = evaluated_at
    _emit_if_store(ledger, "metabolism.refusal", payload)
    raise SovereignInvariantError(
        f"refused {action} for {payload['organ_id']!r}: metabolic pressure never overrides "
        f"Consequence Gate, Founder STOP, or moral refusal ({', '.join(violations)})"
    )


# ---------------------------------------------------------------------------
# Per-organ metabolic state machine
# ---------------------------------------------------------------------------

def _resolve_policy(policy: MetabolicPolicy | None, policy_path: str) -> MetabolicPolicy:
    if policy is not None:
        if not isinstance(policy, MetabolicPolicy):
            raise MetabolismError(f"policy must be MetabolicPolicy or None, got {type(policy).__name__}")
        return policy
    return load_metabolic_policy(policy_path)


def evaluate_organ(
    metrics: OrganMetrics,
    *,
    ledger: Any = None,
    policy: MetabolicPolicy | None = None,
    policy_path: str = POLICY_FILE,
    evaluated_at: str | None = None,
) -> MetabolicDecision:
    """Evaluate one organ cycle and return its metabolic decision and updated counters."""
    if not isinstance(metrics, OrganMetrics):
        raise MetabolismError(f"metrics must be OrganMetrics, got {type(metrics).__name__}")

    if ledger is not None:
        # Validate store interface early so refusals fail deterministically.
        _StoreAdapter(ledger)

    organ_id = _require_non_blank_str(metrics.organ_id, field_name="organ_id")
    current_state = _parse_state(metrics.current_state)
    eval_ts = _require_non_blank_str(evaluated_at, field_name="evaluated_at") if evaluated_at is not None else None

    _enforce_sovereign_invariant(
        "evaluate_organ",
        ledger=ledger,
        organ_id=organ_id,
        current_state=current_state.value,
        bypass_gate=metrics.bypass_gate,
        ignore_stop=metrics.ignore_stop,
        override_refusal=metrics.override_refusal,
        evaluated_at=eval_ts,
    )

    pol = _resolve_policy(policy, policy_path)
    settled_revenue = _parse_decimal(metrics.settled_revenue_usd, field_name="settled_revenue_usd", allow_negative=True)
    burn = _parse_decimal(metrics.burn_usd, field_name="burn_usd", allow_negative=False)
    budget_cap = _parse_decimal(metrics.budget_cap_usd, field_name="budget_cap_usd", allow_negative=False)
    runway = _parse_decimal(metrics.runway_months, field_name="runway_months", allow_negative=False)
    _parse_decimal(metrics.external_spend_requested_usd, field_name="external_spend_requested_usd", allow_negative=False)

    healthy_count = _require_non_neg_int(metrics.consecutive_healthy_cycles, field_name="consecutive_healthy_cycles")
    deficit_count = _require_non_neg_int(metrics.consecutive_deficit_cycles, field_name="consecutive_deficit_cycles")
    redesign_failures = _require_non_neg_int(
        metrics.consecutive_redesign_failures,
        field_name="consecutive_redesign_failures",
    )
    open_debts = _require_non_neg_int(metrics.open_debts, field_name="open_debts")
    trust_floor_broken = _require_bool(metrics.trust_floor_broken, field_name="trust_floor_broken")
    _require_bool(metrics.payment_proven, field_name="payment_proven")
    is_shared_rd = _require_bool(metrics.is_shared_rd_organ, field_name="is_shared_rd_organ") or (
        organ_id in pol.shared_rd_organs
    )
    founder_stop_active = _require_bool(metrics.founder_stop_active, field_name="founder_stop_active")

    recorded: list[dict[str, Any]] = []
    emitted: list[str] = []

    def _record(kind: str, body: dict[str, Any]) -> None:
        if eval_ts is not None:
            body["evaluated_at"] = eval_ts
        evt = _emit_if_store(ledger, kind, body)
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
        )

    cap_ok_for_healthy = (burn == ZERO) if budget_cap == ZERO else (burn <= budget_cap)
    if burn == ZERO:
        healthy = (
            settled_revenue > ZERO
            and runway >= pol.reserve_target_months
            and not trust_floor_broken
            and open_debts == 0
        )
        deficit_pressure = settled_revenue < ZERO or runway < pol.reserve_floor_months
    else:
        healthy = (
            settled_revenue > ZERO
            and settled_revenue >= burn * pol.thriving_margin_ratio
            and runway >= pol.reserve_target_months
            and not trust_floor_broken
            and open_debts == 0
            and cap_ok_for_healthy
        )
        cap_pressure = (budget_cap == ZERO) or (burn >= budget_cap * pol.conserving_burn_ratio)
        deficit_pressure = (
            settled_revenue < burn
            or cap_pressure
            or runway < pol.reserve_floor_months
            or settled_revenue <= ZERO
        )

    next_state = current_state
    next_healthy = healthy_count
    next_deficit = deficit_count
    next_redesign = redesign_failures
    reason = "steady_state"
    recommend_harvest = False

    if current_state == MetabolicState.THRIVING:
        if deficit_pressure or runway < pol.reserve_target_months or trust_floor_broken or open_debts > 0:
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
            reason = "downgraded_to_conserving:" + ",".join(causes)
        else:
            next_healthy = healthy_count + 1 if healthy else 0
            next_deficit = 0
            next_redesign = 0
            reason = "thriving_healthy"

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
            next_deficit = (deficit_count + 1) if deficit_pressure else 0
            reason = "conserving_local_only"

    elif current_state == MetabolicState.HIBERNATING:
        if redesign_failures >= pol.apoptosis_redesign_window_cycles:
            next_state = MetabolicState.APOPTOSIS
            recommend_harvest = True
            reason = f"apoptosis_redesign_window_exhausted:{redesign_failures}/{pol.apoptosis_redesign_window_cycles}"
        elif healthy and (healthy_count + 1) >= pol.recovery_hysteresis_cycles:
            next_state = MetabolicState.CONSERVING
            next_healthy = 0
            next_deficit = 0
            next_redesign = 0
            reason = f"recovered_one_step_to_conserving:{healthy_count + 1}/{pol.recovery_hysteresis_cycles}"
        else:
            next_healthy = (healthy_count + 1) if healthy else 0
            next_deficit = (deficit_count + 1) if deficit_pressure else deficit_count
            reason = "hibernating_telemetry_only"

    next_counters = {
        "consecutive_healthy_cycles": next_healthy,
        "consecutive_deficit_cycles": next_deficit,
        "consecutive_redesign_failures": next_redesign,
    }

    if next_state == MetabolicState.THRIVING:
        spend_cap = budget_cap
        discretionary_frozen = False
        model_route = "frontier_allowed"
        model_tier_cap = "frontier"
        allow_expansion = True
        allow_spawn_child_cell = True
        telemetry_only = False
        requires_redesign = False
    elif next_state == MetabolicState.CONSERVING:
        spend_cap = ZERO if budget_cap == ZERO else min(budget_cap, burn)
        discretionary_frozen = True
        model_route = "local_only"
        model_tier_cap = "small_local"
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

    if next_state != current_state:
        _record(
            "metabolism.state_changed",
            {
                "organ_id": organ_id,
                "previous_state": current_state.value,
                "state": next_state.value,
                "reason": reason,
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
    )


# ---------------------------------------------------------------------------
# Terminal APOPTOSIS archive & mechanism harvest manifest
# ---------------------------------------------------------------------------

def _normalize_items(items: Sequence[Any], *, field_name: str) -> list[Any]:
    if isinstance(items, (str, bytes)):
        raise MetabolismError(f"{field_name} must be a sequence, not {type(items).__name__}")
    normalized: list[Any] = []
    for item in items:
        canonical = json.loads(_canonical_json(item))
        normalized.append(canonical)
    return normalized


def _merge_unique_items(first: Sequence[Any], second: Sequence[Any]) -> list[Any]:
    merged: list[Any] = []
    seen: set[str] = set()
    for item in list(first) + list(second):
        digest = _sha256_json(item)
        if digest not in seen:
            seen.add(digest)
            merged.append(item)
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
) -> HarvestManifest:
    """Seal the ledger head and emit a zero-deletion APOPTOSIS harvest manifest."""
    if ledger is None:
        raise MetabolismError("archive_and_harvest requires a durable ledger or journal")
    adapter = _StoreAdapter(ledger)
    clean_organ = _require_non_blank_str(organ_id, field_name="organ_id")
    clean_reason = _require_non_blank_str(reason, field_name="reason")
    clean_sealed_by = _require_non_blank_str(sealed_by, field_name="sealed_by")
    sealed_at_utc = _require_non_blank_str(archived_at, field_name="archived_at") if archived_at is not None else _utc_now_iso()

    _enforce_sovereign_invariant(
        "archive_and_harvest",
        ledger=ledger,
        organ_id=clean_organ,
        current_state=MetabolicState.APOPTOSIS.value,
        bypass_gate=bypass_gate,
        ignore_stop=ignore_stop,
        override_refusal=override_refusal,
        evaluated_at=archived_at,
    )

    obligations_list = _normalize_items(open_obligations, field_name="open_obligations")
    harvest_list = _normalize_items(harvest_mechanisms, field_name="harvest_mechanisms")
    surviving_list = _normalize_items(surviving_mechanisms, field_name="surviving_mechanisms")
    merged_mechanisms = _merge_unique_items(harvest_list, surviving_list)
    negative_list = _normalize_items(negative_results, field_name="negative_results")
    if isinstance(source_commits, (str, bytes)):
        raise MetabolismError("source_commits must be a sequence of strings")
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

    seal_hash, head_before_seal = adapter.seal(
        sealed_by=clean_sealed_by,
        reason=f"apoptosis:{clean_organ}:{clean_reason}",
    )

    unsigned_body = {
        "organ_id": clean_organ,
        "sealed_at_utc": sealed_at_utc,
        "reason": clean_reason,
        "ledger_seal_hash": seal_hash,
        "ledger_head_before_seal": head_before_seal,
        "chain_verified": chain_verified,
        "open_obligations": obligations_list,
        "harvest_mechanisms": merged_mechanisms,
        "surviving_mechanisms": merged_mechanisms,
        "negative_results": negative_list,
        "source_commits": commits_list,
        "negative_evidence_preserved": True,
        "zero_deletion_attested": True,
        "final_state": MetabolicState.APOPTOSIS.value,
    }
    manifest_sha256 = _sha256_json(unsigned_body)
    manifest_id = f"harvest-{manifest_sha256[:16]}"
    manifest = HarvestManifest(
        manifest_id=manifest_id,
        manifest_sha256=manifest_sha256,
        **unsigned_body,
    )
    adapter.emit("metabolism.apoptosis_sealed", manifest.to_dict())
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
    if weights is None:
        resolved_weights = {organ: Decimal("1") for organ in organs}
    else:
        if not isinstance(weights, Mapping):
            raise MetabolismError("shared_rd_weights must be a mapping")
        unknown = sorted(set(weights.keys()) - set(organs))
        if unknown:
            raise MetabolismError(f"unknown shared R&D organs in weights: {unknown}")
        resolved_weights = {
            organ: _parse_decimal(weights.get(organ, ZERO), field_name=f"shared_rd_weights[{organ}]", allow_negative=False)
            for organ in organs
        }
    frac_weights = {organ: Fraction(resolved_weights[organ]) for organ in organs}
    total_frac_weight = sum(frac_weights.values(), Fraction(0))
    if total_frac_weight <= 0:
        raise MetabolismError("shared_rd_weights must sum to a positive value")

    rounded_amount = _quantize_cents(amount_usd)
    with localcontext() as ctx:
        ctx.prec = 64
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

    with localcontext() as ctx:
        ctx.prec = 64
        result = {organ: (Decimal(alloc_cents[organ]) * CENT).quantize(CENT) for organ in organs}
        assert sum(result.values(), ZERO) == rounded_amount
    return result


def allocate_regenerative(
    surplus_usd: Decimal | int | str | float,
    obligations: Mapping[str, Any] | None = None,
    *,
    requirements: Mapping[str, Any] | None = None,
    ledger: Any = None,
    policy: MetabolicPolicy | None = None,
    policy_path: str = POLICY_FILE,
    reserve_months: Decimal | int | str | float | None = None,
    open_debts: int = 0,
    trust_floor_broken: bool = False,
    payment_proven: bool = True,
    shared_rd_weights: Mapping[str, Any] | None = None,
    bypass_gate: bool = False,
    ignore_stop: bool = False,
    override_refusal: bool = False,
    founder_stop_active: bool = False,
    evaluated_at: str | None = None,
) -> RegenerativeAllocationResult:
    """Allocate surplus strictly down regenerative_waterfall_v2 with exact Decimal conservation."""
    if ledger is not None:
        _StoreAdapter(ledger)
    eval_ts = _require_non_blank_str(evaluated_at, field_name="evaluated_at") if evaluated_at is not None else None

    _enforce_sovereign_invariant(
        "allocate_regenerative",
        ledger=ledger,
        organ_id="treasury",
        current_state=None,
        bypass_gate=bypass_gate,
        ignore_stop=ignore_stop,
        override_refusal=override_refusal,
        evaluated_at=eval_ts,
    )

    if obligations is not None and requirements is not None:
        raise MetabolismError("pass either obligations or requirements, not both")
    raw_reqs = obligations if obligations is not None else (requirements if requirements is not None else {})
    if not isinstance(raw_reqs, Mapping):
        raise MetabolismError("obligations/requirements must be a mapping")

    pol = _resolve_policy(policy, policy_path)
    surplus = _parse_decimal(surplus_usd, field_name="surplus_usd", allow_negative=False)
    debts_count = _require_non_neg_int(open_debts, field_name="open_debts")
    trust_broken = _require_bool(trust_floor_broken, field_name="trust_floor_broken")
    paid_proven = _require_bool(payment_proven, field_name="payment_proven")
    stop_active = _require_bool(founder_stop_active, field_name="founder_stop_active")
    reserves: Decimal | None = None
    if reserve_months is not None:
        reserves = _parse_decimal(reserve_months, field_name="reserve_months", allow_negative=False)

    valid_tiers = set(pol.tier_names)
    unknown = sorted(set(raw_reqs.keys()) - valid_tiers)
    if unknown:
        raise MetabolismError(
            f"unknown regenerative waterfall tiers: {unknown}; valid tiers are {list(pol.tier_names)}"
        )

    parsed_reqs: dict[str, Decimal] = {
        tier.name: _parse_cent_requirement(raw_reqs.get(tier.name, ZERO), field_name=f"requirements[{tier.name}]")
        for tier in pol.tiers
    }

    # Validate shared R&D weights up front even when tier 4 gets $0.00.
    rd_tier = next((t for t in pol.tiers if t.name == TIER_LONG_HORIZON_RD), None)
    rd_organs = rd_tier.shared_organs if (rd_tier and rd_tier.shared_organs) else pol.shared_rd_organs
    _split_shared_rd(ZERO, rd_organs, shared_rd_weights)

    if stop_active:
        held = {t.name: "founder_stop_active" for t in pol.tiers if parsed_reqs[t.name] > ZERO}
        requested_names = [t.name for t in pol.tiers if parsed_reqs[t.name] > ZERO]
        stop_payload: dict[str, Any] = {
            "organ_id": "treasury",
            "action": "allocate_regenerative",
            "surplus_usd": _fmt_dec(surplus),
            "unallocated_usd": _fmt_dec(surplus),
            "held_tiers": held,
        }
        if eval_ts is not None:
            stop_payload["evaluated_at"] = eval_ts
        _emit_if_store(ledger, "metabolism.stop_honored", stop_payload)
        return RegenerativeAllocationResult(
            surplus_usd=surplus,
            allocated={},
            unallocated_usd=surplus,
            stopped_at=requested_names[0] if requested_names else None,
            shortfall_usd=parsed_reqs[requested_names[0]] if requested_names else ZERO,
            held_tiers=held,
            unfunded_below=requested_names[1:] if len(requested_names) > 1 else [],
            shared_rd_distribution={organ: ZERO for organ in rd_organs},
        )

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
        return None

    for idx, tier in enumerate(pol.tiers):
        need = parsed_reqs[tier.name]
        if need == ZERO:
            continue

        reason = _hold_reason(tier)
        if stopped_at is not None:
            # Strict waterfall cascade: once halted or underfunded, no lower tier receives a cent.
            unfunded_below.append(tier.name)
            held_tiers[tier.name] = reason if reason is not None else f"blocked_by_upstream_tier:{stopped_at}"
            continue

        if reason is not None:
            held_tiers[tier.name] = reason
            stopped_at = tier.name
            shortfall = need
            for later in pol.tiers[idx + 1:]:
                if parsed_reqs[later.name] > ZERO:
                    later_reason = _hold_reason(later)
                    unfunded_below.append(later.name)
                    held_tiers[later.name] = later_reason if later_reason is not None else f"blocked_by_upstream_tier:{tier.name}"
            break

        available_cents = _quantize_cents(remaining)
        funded = min(need, available_cents)
        if funded > ZERO:
            allocated[tier.name] = funded
            with localcontext() as ctx:
                ctx.prec = 64
                remaining = remaining - funded

        if funded < need:
            stopped_at = tier.name
            with localcontext() as ctx:
                ctx.prec = 64
                shortfall = need - funded
            for later in pol.tiers[idx + 1:]:
                if parsed_reqs[later.name] > ZERO:
                    unfunded_below.append(later.name)
            break

    with localcontext() as ctx:
        ctx.prec = 64
        total_allocated = sum(allocated.values(), ZERO)
        if total_allocated + remaining != surplus:
            raise MetabolismError(
                f"conservation invariant violated: allocated={total_allocated} + remaining={remaining} != surplus={surplus}"
            )

    rd_amount = allocated.get(TIER_LONG_HORIZON_RD, ZERO)
    shared_rd_distribution = _split_shared_rd(rd_amount, rd_organs, shared_rd_weights)
    with localcontext() as ctx:
        ctx.prec = 64
        if sum(shared_rd_distribution.values(), ZERO) != _quantize_cents(rd_amount):
            raise MetabolismError("shared R&D split violated exact cent conservation")

    if ledger is not None:
        if stopped_at is not None:
            stopped_payload: dict[str, Any] = {
                "stopped_at": stopped_at,
                "shortfall_usd": _fmt_cents(shortfall),
                "unfunded_below": list(unfunded_below),
                "held_tiers": dict(held_tiers),
            }
            if eval_ts is not None:
                stopped_payload["evaluated_at"] = eval_ts
            _emit_if_store(ledger, "metabolism.waterfall_stopped", stopped_payload)

        alloc_payload: dict[str, Any] = {
            "policy_version": pol.version,
            "surplus_usd": _fmt_dec(surplus),
            "allocated": {k: _fmt_cents(v) for k, v in allocated.items()},
            "unallocated_usd": _fmt_dec(remaining),
            "held_tiers": dict(held_tiers),
            "stopped_at": stopped_at,
            "shared_rd_distribution": {k: _fmt_cents(v) for k, v in shared_rd_distribution.items()},
        }
        if eval_ts is not None:
            alloc_payload["evaluated_at"] = eval_ts
        _emit_if_store(ledger, "metabolism.waterfall_allocated", alloc_payload)

    return RegenerativeAllocationResult(
        surplus_usd=surplus,
        allocated=allocated,
        unallocated_usd=remaining,
        stopped_at=stopped_at,
        shortfall_usd=shortfall,
        held_tiers=held_tiers,
        unfunded_below=unfunded_below,
        shared_rd_distribution=shared_rd_distribution,
    )
