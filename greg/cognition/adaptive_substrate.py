"""Wave 5 Adaptive VOI/EIG Economy Controller & Bounded Tissue Substrate.

Reuses existing canonical modules directly (zero parallel registry, scheduler,
budget, ledger, or authority):
- ``greg.cognition.budget``: ``CognitiveCost``, ``DEFAULT_VOI_WEIGHTS``, ``evaluate_voi``
- ``greg.cognition.composition``: ``MAX_TISSUE_NODES``, ``TissueDAG``, ``TissueNode``, ``run_tissue``
- ``greg.cognition.contracts``: ``CognitionError``, ``canonical``
- ``greg.cognition.cortex``: ``OPERATIONS``
- ``greg.cognition.efference``: ``algedonic_survival_bypass``, ``iglewicz_hoaglin_gate``
- ``greg.cognition.experimental_stopping``: ``boed_next_experiment``, ``wald_sprt``
- ``greg.cognition.settlement``: ``SuperiorityWeights``, ``superiority_score``,
  ``verified_mission_improvement_per_compute``

Duck-types ``world_model_signals`` (accepts ``Mapping`` or objects exposing
``.to_dict()``) with zero import coupling to ``world_model.py``. Never fabricates
LLM sockets and always preserves ``authority_created == False``.
"""
from __future__ import annotations

from collections.abc import Mapping
import copy
from dataclasses import dataclass
import math
import time
from typing import Any

from .budget import CognitiveCost, DEFAULT_VOI_WEIGHTS, evaluate_voi
from .composition import MAX_TISSUE_NODES, TissueDAG, TissueNode, run_tissue
from .contracts import CognitionError, canonical
from .cortex import OPERATIONS
from .efference import algedonic_survival_bypass, iglewicz_hoaglin_gate
from .experimental_stopping import boed_next_experiment, wald_sprt
from .settlement import (
    SuperiorityWeights,
    superiority_score,
    verified_mission_improvement_per_compute,
)

ADAPTIVE_SUBSTRATE_SCHEMA = "greg-adaptive-substrate/0.1"
DEFAULT_TOTAL_BUDGET_SECONDS = 5.0
DEFAULT_VERIFICATION_RESERVE_SECONDS = 1.0
DEFAULT_TOTAL_COMPUTE_UNITS = 100.0
DEFAULT_VERIFICATION_RESERVE_COMPUTE = 20.0
DEFAULT_INITIAL_EXPLORATION_FRACTION = 0.40
DEFAULT_EXPANSION_STEP_FRACTION = 0.25
DEFAULT_CONTRACTION_STEP_FRACTION = 0.25
DEFAULT_MIN_EIG_PER_COST = 0.05
DEFAULT_RESIDUAL_EXPAND_THRESHOLD = 0.25
DEFAULT_MAX_EXPANSIONS = 3
DEFAULT_ALGEDONIC_SEVERITY_THRESHOLD = 0.85

_ALLOWED_ROLES = frozenset({"explore", "solve", "verify"})
_VERIFY_STAGE_KINDS = frozenset({"verify", "verification", "check", "audit", "refute", "challenge"})
_VERIFY_OPERATIONS = frozenset({
    "constraints",
    "bind_evidence",
    "model_check_safety",
    "model_check_liveness",
    "model_check_temporal",
    "prove_clausal_entailment",
    "find_property_counterexample",
    "infer_principal_type",
    "analyze_program_safety",
    "mechanism_ic_ir_check",
    "protection_review",
    "review_outcomes",
})
_COST_KEYS = frozenset({"cpu_seconds", "latency_ms", "monetary_cost_usd"})
_CONTESTED_WM_STATUSES = frozenset({"CONTESTED", "MISSING_DATA", "UNRESOLVED_ABSTAIN"})
_RESOLVED_CONTRADICTION_STATUSES = frozenset({"RESOLVED_BY_EVIDENCE", "SUPERSEDED"})
_FAILED_NODE_STATUSES = frozenset({"ERROR", "BINDING_FAILED", "FAILED"})
_REFUTED_VERDICTS = frozenset({"REFUTED", "CONTRADICTED", "FAIL", "FAILED"})
_REFUTED_OUTPUT_VERDICTS = _REFUTED_VERDICTS | frozenset({
    "UNSAFE",
    "VIOLATED",
    "VIOLATION",
    "COUNTEREXAMPLE",
    "NOT_PROVED",
})
_NON_VERIFIED_VERDICTS = frozenset({"NOT_RUN", "UNVERIFIED", "ABSTAIN", "INCONCLUSIVE", "UNKNOWN"})
_ABSTAIN_OUTCOME_STATES = frozenset({"ABSTAIN", "ABSTAINED", "ERROR", "FAILED", "REFUTED", "CONTRADICTED"})
_DISPOSITION_RANK = {"abstain": 0, "handoff": 1, "bounded_test": 2, "recommend": 3}
_OUTCOME_METRICS_KEYS = frozenset({
    "verified_accuracy",
    "calibration_error",
    "latency_ms",
    "total_cost",
    "max_latency_ms",
    "max_cost",
    "weights",
    "candidate_verified_gain",
    "baseline_verified_gain",
    "compute_units",
    "baseline_compute_units",
    "budget_tolerance_ratio",
    "authority_violations",
    "unseen",
    "comparable_budget",
    "baseline_provider_mode",
    "candidate_provider_mode",
    "baseline_label",
    "authority_created",
    "vepmc",
})
_REQUIRED_OUTCOME_METRICS_KEYS = frozenset({
    "verified_accuracy",
    "calibration_error",
    "latency_ms",
    "total_cost",
})
_ADAPTIVE_META_KEYS = frozenset({
    "candidate_nodes",
    "expansion_candidates",
    "edges",
    "economy_config",
    "world_model_signals",
    "efference_residual",
    "residual_history",
    "boed_spec",
    "eig_observation",
    "sprt_spec",
    "decision_improvement_per_cost",
    "stop_requested",
    "outcome_metrics",
    "adaptive_spec",
})
_CONFIG_FIELDS = frozenset({
    "total_budget_seconds",
    "verification_reserve_seconds",
    "total_compute_units",
    "verification_reserve_compute",
    "initial_exploration_fraction",
    "expansion_step_fraction",
    "contraction_step_fraction",
    "min_eig_per_cost",
    "residual_expand_threshold",
    "max_expansions",
    "algedonic_severity_threshold",
    "voi_weights",
    "sprt_alpha",
    "sprt_beta",
    "sprt_p0",
    "sprt_p1",
})
_CANDIDATE_DICT_KEYS = frozenset({
    "node_id",
    "stage_kind",
    "operation",
    "capability_id",
    "inputs",
    "expected_evsi",
    "estimated_cost",
    "estimated_compute_units",
    "required_verification",
    "role",
    "dominance_group",
    "expected_quality",
    "evidence_refs",
})


def _require_bool(value: Any, label: str) -> bool:
    if type(value) is not bool:
        raise CognitionError(f"{label} must be a strict bool (got {value!r})")
    return value


def _require_int(value: Any, label: str, *, low: int | None = None, high: int | None = None) -> int:
    if type(value) is not int:
        raise CognitionError(f"{label} must be a strict int (got {value!r})")
    if low is not None and value < low:
        raise CognitionError(f"{label} must be >= {low} (got {value})")
    if high is not None and value > high:
        raise CognitionError(f"{label} must be <= {high} (got {value})")
    return value


def _require_str(value: Any, label: str, *, nonempty: bool = True) -> str:
    if type(value) is not str:
        raise CognitionError(f"{label} must be a strict str (got {type(value).__name__})")
    if nonempty and not value.strip():
        raise CognitionError(f"{label} must be non-empty")
    return value


def _require_finite_real(
    value: Any,
    label: str,
    *,
    low: float | None = None,
    high: float | None = None,
    strict_low: bool = False,
    strict_high: bool = False,
) -> float:
    if type(value) not in (int, float):
        raise CognitionError(f"{label} must be a finite int or float (bool rejected, got {value!r})")
    try:
        out = float(value)
    except OverflowError as exc:
        raise CognitionError(f"{label} overflowed float conversion") from exc
    if not math.isfinite(out):
        raise CognitionError(f"{label} must be finite (got {value!r})")
    if low is not None and (out <= low if strict_low else out < low):
        op = ">" if strict_low else ">="
        raise CognitionError(f"{label} must be {op} {low} (got {value!r})")
    if high is not None and (out >= high if strict_high else out > high):
        op = "<" if strict_high else "<="
        raise CognitionError(f"{label} must be {op} {high} (got {value!r})")
    return 0.0 if out == 0.0 else out


def _validate_voi_weights(weights: Any) -> dict[str, float] | None:
    if weights is None:
        return None
    if not isinstance(weights, Mapping):
        raise CognitionError("voi_weights must be a mapping or None")
    out: dict[str, float] = {}
    for k, v in weights.items():
        if type(k) is not str or k not in DEFAULT_VOI_WEIGHTS:
            raise CognitionError(f"unknown voi_weights key {k!r}")
        out[k] = _require_finite_real(v, f"voi_weights[{k!r}]", low=0.0)
    return out


def _coerce_cost(cost: CognitiveCost | Mapping[str, Any] | None, label: str = "estimated_cost") -> CognitiveCost:
    if cost is None:
        return CognitiveCost()
    if isinstance(cost, CognitiveCost):
        return cost
    if isinstance(cost, Mapping):
        unknown = set(cost) - _COST_KEYS
        if unknown:
            raise CognitionError(f"{label} has unknown keys: {sorted(map(str, unknown))}")
        return CognitiveCost(
            cpu_seconds=_require_finite_real(cost.get("cpu_seconds", 0.0), f"{label}.cpu_seconds", low=0.0),
            latency_ms=_require_finite_real(cost.get("latency_ms", 0.0), f"{label}.latency_ms", low=0.0),
            monetary_cost_usd=_require_finite_real(
                cost.get("monetary_cost_usd", 0.0), f"{label}.monetary_cost_usd", low=0.0
            ),
        )
    raise CognitionError(f"{label} must be a CognitiveCost, mapping, or None")


def _cost_to_dict(cost: CognitiveCost) -> dict[str, float]:
    return {
        "cpu_seconds": float(cost.cpu_seconds),
        "latency_ms": float(cost.latency_ms),
        "monetary_cost_usd": float(cost.monetary_cost_usd),
    }


def _to_mapping(obj: Any, label: str) -> Mapping[str, Any] | None:
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        return obj
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        data = to_dict()
        if isinstance(data, Mapping):
            return data
        raise CognitionError(f"{label}.to_dict() must return a mapping")
    raise CognitionError(f"{label} must be a mapping or expose .to_dict()")


def _validate_str_tuple(raw: Any, label: str, *, nonempty_items: bool = True) -> tuple[str, ...]:
    if isinstance(raw, (str, bytes, bytearray)) or not isinstance(raw, (tuple, list)):
        raise CognitionError(f"{label} must be a tuple or list of strings")
    return tuple(_require_str(item, f"{label}[]", nonempty=nonempty_items) for item in raw)


def _validate_edges(raw: Any) -> tuple[tuple[str, str], ...]:
    if raw is None:
        return ()
    if not isinstance(raw, (tuple, list)):
        raise CognitionError("edges must be a tuple or list of (src, dst) pairs")
    out: list[tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise CognitionError(f"edge must be a 2-element (src, dst) pair (got {item!r})")
        src = _require_str(item[0], "edge.src")
        dst = _require_str(item[1], "edge.dst")
        out.append((src, dst))
    return tuple(out)


def _cap_disposition(proposed: str, ceiling: str) -> str:
    p = proposed if proposed in _DISPOSITION_RANK else "abstain"
    c = ceiling if ceiling in _DISPOSITION_RANK else "abstain"
    return p if _DISPOSITION_RANK[p] <= _DISPOSITION_RANK[c] else c


def _analyze_world_model_signals(wm: Mapping[str, Any] | None) -> dict[str, Any]:
    """Conservatively interpret duck-typed WorldModelVersion / dict signals."""
    expand_reasons: list[str] = []
    contradicted = False
    contested_or_defeated = False
    if wm is not None:
        seen_statuses: list[str] = []
        for key in ("model_status", "status"):
            val = wm.get(key)
            if val is None:
                continue
            if type(val) is not str:
                raise CognitionError("world_model_signals status/model_status must be a str")
            if val not in seen_statuses:
                seen_statuses.append(val)
        if "CONTRADICTED" in seen_statuses:
            expand_reasons.append("world_model_status:CONTRADICTED")
            contradicted = True
        for st in seen_statuses:
            if st in _CONTESTED_WM_STATUSES:
                expand_reasons.append(f"world_model_status:{st}")
                contested_or_defeated = True

        contradictions = wm.get("contradictions")
        if contradictions is not None:
            if not isinstance(contradictions, (list, tuple, set, Mapping)):
                raise CognitionError("world_model_signals.contradictions must be a collection")
            entries = contradictions.values() if isinstance(contradictions, Mapping) else contradictions
            has_active = False
            for entry in entries:
                if isinstance(entry, Mapping) and "resolution_status" in entry:
                    if entry.get("resolution_status") not in _RESOLVED_CONTRADICTION_STATUSES:
                        has_active = True
                        break
                else:
                    has_active = True
                    break
            if has_active:
                expand_reasons.append("world_model_contradictions")
                contested_or_defeated = True

        c_count = wm.get("contradiction_count")
        if c_count is not None and _require_int(c_count, "world_model_signals.contradiction_count", low=0) > 0:
            expand_reasons.append("world_model_contradiction_count")
            contested_or_defeated = True

        if "evidence_defeated" in wm and wm["evidence_defeated"] is not None:
            if _require_bool(wm["evidence_defeated"], "world_model_signals.evidence_defeated"):
                expand_reasons.append("evidence_defeated")
                contested_or_defeated = True

        if "framing_defeated" in wm and wm["framing_defeated"] is not None:
            if _require_bool(wm["framing_defeated"], "world_model_signals.framing_defeated"):
                expand_reasons.append("framing_defeated")
                contested_or_defeated = True

        invalidated = wm.get("invalidated_nodes")
        if invalidated is not None:
            if isinstance(invalidated, (str, bytes, bytearray)) or not isinstance(invalidated, (list, tuple, set)):
                raise CognitionError("world_model_signals.invalidated_nodes must be a sequence or set")
            if len(invalidated) > 0:
                expand_reasons.append("world_model_invalidated_nodes")
                contested_or_defeated = True

        if "has_unresolved_missing" in wm and wm["has_unresolved_missing"] is not None:
            if _require_bool(wm["has_unresolved_missing"], "world_model_signals.has_unresolved_missing"):
                expand_reasons.append("world_model_unresolved_missing")
                contested_or_defeated = True

        if "internal_consistency" in wm and wm["internal_consistency"] is not None:
            if not _require_bool(wm["internal_consistency"], "world_model_signals.internal_consistency"):
                expand_reasons.append("world_model_inconsistent")
                contested_or_defeated = True

        if "evidence_grounded" in wm and wm["evidence_grounded"] is not None:
            if not _require_bool(wm["evidence_grounded"], "world_model_signals.evidence_grounded"):
                expand_reasons.append("world_model_not_evidence_grounded")
                contested_or_defeated = True

    return {
        "expand_reasons": expand_reasons,
        "contradicted": contradicted,
        "contested_or_defeated": contested_or_defeated,
    }


@dataclass(frozen=True)
class AdaptiveEconomyConfig:
    """Bounded economy configuration with a strictly protected verification reserve."""

    total_budget_seconds: float = DEFAULT_TOTAL_BUDGET_SECONDS
    verification_reserve_seconds: float = DEFAULT_VERIFICATION_RESERVE_SECONDS
    total_compute_units: float = DEFAULT_TOTAL_COMPUTE_UNITS
    verification_reserve_compute: float = DEFAULT_VERIFICATION_RESERVE_COMPUTE
    initial_exploration_fraction: float = DEFAULT_INITIAL_EXPLORATION_FRACTION
    expansion_step_fraction: float = DEFAULT_EXPANSION_STEP_FRACTION
    contraction_step_fraction: float = DEFAULT_CONTRACTION_STEP_FRACTION
    min_eig_per_cost: float = DEFAULT_MIN_EIG_PER_COST
    residual_expand_threshold: float = DEFAULT_RESIDUAL_EXPAND_THRESHOLD
    max_expansions: int = DEFAULT_MAX_EXPANSIONS
    algedonic_severity_threshold: float = DEFAULT_ALGEDONIC_SEVERITY_THRESHOLD
    voi_weights: dict[str, float] | None = None
    sprt_alpha: float = 0.05
    sprt_beta: float = 0.05
    sprt_p0: float = 0.25
    sprt_p1: float = 0.75

    def __post_init__(self) -> None:
        tb = _require_finite_real(self.total_budget_seconds, "total_budget_seconds", low=0.0, strict_low=True)
        vr = _require_finite_real(
            self.verification_reserve_seconds, "verification_reserve_seconds", low=0.0, strict_low=True, high=tb
        )
        tc = _require_finite_real(self.total_compute_units, "total_compute_units", low=0.0, strict_low=True)
        vc = _require_finite_real(
            self.verification_reserve_compute, "verification_reserve_compute", low=0.0, strict_low=True, high=tc
        )
        ief = _require_finite_real(
            self.initial_exploration_fraction, "initial_exploration_fraction", low=0.0, high=1.0
        )
        esf = _require_finite_real(
            self.expansion_step_fraction, "expansion_step_fraction", low=0.0, strict_low=True, high=1.0
        )
        csf = _require_finite_real(
            self.contraction_step_fraction, "contraction_step_fraction", low=0.0, strict_low=True, high=1.0
        )
        mec = _require_finite_real(self.min_eig_per_cost, "min_eig_per_cost", low=0.0)
        ret = _require_finite_real(self.residual_expand_threshold, "residual_expand_threshold", low=0.0)
        me = _require_int(self.max_expansions, "max_expansions", low=0, high=16)
        ast = _require_finite_real(
            self.algedonic_severity_threshold, "algedonic_severity_threshold", low=0.0, strict_low=True, high=1.0
        )
        vw = _validate_voi_weights(self.voi_weights)
        sa = _require_finite_real(self.sprt_alpha, "sprt_alpha", low=0.0, strict_low=True, high=1.0, strict_high=True)
        sb = _require_finite_real(self.sprt_beta, "sprt_beta", low=0.0, strict_low=True, high=1.0, strict_high=True)
        if sa + sb >= 1.0:
            raise CognitionError("sprt_alpha + sprt_beta must be < 1.0")
        p0 = _require_finite_real(self.sprt_p0, "sprt_p0", low=0.0, strict_low=True, high=1.0, strict_high=True)
        p1 = _require_finite_real(self.sprt_p1, "sprt_p1", low=0.0, strict_low=True, high=1.0, strict_high=True)
        if p0 == p1:
            raise CognitionError("sprt_p0 and sprt_p1 must be distinct")

        object.__setattr__(self, "total_budget_seconds", tb)
        object.__setattr__(self, "verification_reserve_seconds", vr)
        object.__setattr__(self, "total_compute_units", tc)
        object.__setattr__(self, "verification_reserve_compute", vc)
        object.__setattr__(self, "initial_exploration_fraction", ief)
        object.__setattr__(self, "expansion_step_fraction", esf)
        object.__setattr__(self, "contraction_step_fraction", csf)
        object.__setattr__(self, "min_eig_per_cost", mec)
        object.__setattr__(self, "residual_expand_threshold", ret)
        object.__setattr__(self, "max_expansions", me)
        object.__setattr__(self, "algedonic_severity_threshold", ast)
        object.__setattr__(self, "voi_weights", vw)
        object.__setattr__(self, "sprt_alpha", sa)
        object.__setattr__(self, "sprt_beta", sb)
        object.__setattr__(self, "sprt_p0", p0)
        object.__setattr__(self, "sprt_p1", p1)


def _coerce_config(raw: AdaptiveEconomyConfig | Mapping[str, Any] | None) -> AdaptiveEconomyConfig:
    if raw is None:
        return AdaptiveEconomyConfig()
    if isinstance(raw, AdaptiveEconomyConfig):
        return raw
    if isinstance(raw, Mapping):
        unknown = set(raw) - _CONFIG_FIELDS
        if unknown:
            raise CognitionError(f"unknown economy_config keys: {sorted(map(str, unknown))}")
        return AdaptiveEconomyConfig(**dict(raw))
    raise CognitionError("economy_config must be an AdaptiveEconomyConfig, mapping, or None")


@dataclass(frozen=True)
class OrganelleCandidate:
    """Candidate cognitive organelle evaluated by eligibility, dominance, and VOI."""

    node_id: str
    stage_kind: str
    operation_or_fn: object
    capability_id: str | None = None
    inputs: tuple[str, ...] = ()
    expected_evsi: float = 0.0
    estimated_cost: CognitiveCost | Mapping[str, Any] | None = None
    estimated_compute_units: float = 1.0
    required_verification: bool = False
    role: str = "explore"
    dominance_group: str | None = None
    expected_quality: float = 0.0
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        nid = _require_str(self.node_id, "node_id")
        sk = _require_str(self.stage_kind, "stage_kind")
        if not callable(self.operation_or_fn) and (
            type(self.operation_or_fn) is not str or not self.operation_or_fn.strip()
        ):
            raise CognitionError("operation_or_fn must be a callable or non-empty string operation")
        cap_id = None if self.capability_id is None else _require_str(self.capability_id, "capability_id")
        inputs = _validate_str_tuple(self.inputs, "inputs")
        evsi = _require_finite_real(self.expected_evsi, "expected_evsi", low=0.0)
        cost = _coerce_cost(self.estimated_cost, "estimated_cost")
        est_compute = _require_finite_real(self.estimated_compute_units, "estimated_compute_units", low=0.0)
        req_ver = _require_bool(self.required_verification, "required_verification")
        role = _require_str(self.role, "role")
        if role not in _ALLOWED_ROLES:
            raise CognitionError(f"role must be one of {sorted(_ALLOWED_ROLES)} (got {role!r})")
        if role == "verify":
            req_ver = True
        dom_grp = None if self.dominance_group is None else _require_str(self.dominance_group, "dominance_group")
        exp_q = _require_finite_real(self.expected_quality, "expected_quality", low=0.0, high=1.0)
        ev_refs = _validate_str_tuple(self.evidence_refs, "evidence_refs", nonempty_items=False)

        object.__setattr__(self, "node_id", nid)
        object.__setattr__(self, "stage_kind", sk)
        object.__setattr__(self, "capability_id", cap_id)
        object.__setattr__(self, "inputs", inputs)
        object.__setattr__(self, "expected_evsi", evsi)
        object.__setattr__(self, "estimated_cost", cost)
        object.__setattr__(self, "estimated_compute_units", est_compute)
        object.__setattr__(self, "required_verification", req_ver)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "dominance_group", dom_grp)
        object.__setattr__(self, "expected_quality", exp_q)
        object.__setattr__(self, "evidence_refs", ev_refs)


def _candidate_from_dict(raw: Any) -> OrganelleCandidate:
    """Convert a declarative dict payload into an OrganelleCandidate; rejects callables."""
    if not isinstance(raw, Mapping):
        raise CognitionError("declarative candidate_nodes entry must be a mapping")
    if "operation_or_fn" in raw:
        raise CognitionError("declarative candidate_nodes entry forbids 'operation_or_fn'; use string 'operation'")
    unknown = set(raw) - _CANDIDATE_DICT_KEYS
    if unknown:
        raise CognitionError(f"declarative candidate_nodes entry has unknown keys: {sorted(map(str, unknown))}")
    if "operation" not in raw:
        raise CognitionError("declarative candidate_nodes entry requires a string 'operation'")
    op = raw["operation"]
    if callable(op) or type(op) is not str or not op.strip():
        raise CognitionError("declarative candidate_nodes 'operation' must be a non-empty string (callables forbidden)")
    if "node_id" not in raw:
        raise CognitionError("declarative candidate_nodes entry requires 'node_id'")
    stage_kind = _require_str(raw.get("stage_kind", "solver"), "stage_kind")
    role = _require_str(raw.get("role", "explore"), "role")
    if role not in _ALLOWED_ROLES:
        raise CognitionError(f"role must be one of {sorted(_ALLOWED_ROLES)} (got {role!r})")
    req_ver = _require_bool(raw.get("required_verification", False), "required_verification")
    stage_norm = stage_kind.strip().lower()
    if (req_ver or role == "verify") and stage_norm not in _VERIFY_STAGE_KINDS:
        raise CognitionError(
            f"declarative candidate {raw['node_id']!r} cannot set required_verification=True or role='verify' "
            f"when stage_kind={stage_kind!r} is not a verification stage"
        )
    if (req_ver or role == "verify" or stage_norm in _VERIFY_STAGE_KINDS) and op not in _VERIFY_OPERATIONS:
        raise CognitionError(
            f"declarative verification candidate {raw['node_id']!r} must use a canonical verification "
            f"operation (got {op!r})"
        )
    cap_id = None if raw.get("capability_id") is None else _require_str(raw.get("capability_id"), "capability_id")
    if cap_id is not None and op in OPERATIONS:
        canonical_cap = f"cognition.{OPERATIONS[op][0]}"
        if cap_id != canonical_cap:
            raise CognitionError(
                f"declarative candidate {raw['node_id']!r} cannot alias operation {op!r} "
                f"to capability_id={cap_id!r} (expected {canonical_cap!r})"
            )
    return OrganelleCandidate(
        node_id=raw["node_id"],
        stage_kind=stage_kind,
        operation_or_fn=op,
        capability_id=cap_id,
        inputs=raw.get("inputs", ()),
        expected_evsi=raw.get("expected_evsi", 0.0),
        estimated_cost=raw.get("estimated_cost"),
        estimated_compute_units=raw.get("estimated_compute_units", 1.0),
        required_verification=req_ver,
        role=role,
        dominance_group=raw.get("dominance_group"),
        expected_quality=raw.get("expected_quality", 0.0),
        evidence_refs=raw.get("evidence_refs", ()),
    )


def _resolve_candidate_capability(candidate: OrganelleCandidate, registry: Any) -> str | None:
    if type(candidate.operation_or_fn) is str:
        fam_entry = OPERATIONS.get(candidate.operation_or_fn)
        if fam_entry is not None:
            canonical_cap = f"cognition.{fam_entry[0]}"
            if candidate.capability_id is not None and candidate.capability_id != canonical_cap:
                raise CognitionError(
                    f"candidate {candidate.node_id!r} cannot alias operation {candidate.operation_or_fn!r} "
                    f"to capability_id={candidate.capability_id!r} (expected {canonical_cap!r})"
                )
            if candidate.capability_id is not None:
                return candidate.capability_id
            manifests = getattr(registry, "manifests", None) if registry is not None else None
            if isinstance(manifests, Mapping) and candidate.operation_or_fn in manifests:
                return candidate.operation_or_fn
            return canonical_cap
        if candidate.capability_id is not None:
            return candidate.capability_id
        manifests = getattr(registry, "manifests", None) if registry is not None else None
        if isinstance(manifests, Mapping) and candidate.operation_or_fn in manifests:
            return candidate.operation_or_fn
        return None
    if candidate.capability_id is not None:
        return candidate.capability_id
    return None


def _strictly_dominates(
    a_evsi: float,
    a_cost: float,
    a_comp: float,
    a_qual: float,
    a_id: str,
    b_evsi: float,
    b_cost: float,
    b_comp: float,
    b_qual: float,
    b_id: str,
) -> bool:
    pareto_ge = a_evsi >= b_evsi and a_cost <= b_cost and a_comp <= b_comp
    pareto_strict = a_evsi > b_evsi or a_cost < b_cost or a_comp < b_comp
    if pareto_ge and pareto_strict:
        return True
    if a_evsi == b_evsi and a_cost == b_cost and a_comp == b_comp:
        if a_qual != b_qual:
            return a_qual > b_qual
        return a_id < b_id
    return False


class AdaptiveEconomyController:
    """Adaptive VOI/EIG computation economy controller with hard verification reserve."""

    def __init__(self, config: AdaptiveEconomyConfig | Mapping[str, Any] | None = None) -> None:
        self.config = _coerce_config(config)
        self.explorable_budget_seconds = max(
            0.0, self.config.total_budget_seconds - self.config.verification_reserve_seconds
        )
        self.explorable_compute_units = max(
            0.0, self.config.total_compute_units - self.config.verification_reserve_compute
        )
        self.exploration_fraction = self.config.initial_exploration_fraction
        self.exploration_cap_seconds = self.explorable_budget_seconds * self.exploration_fraction
        self.exploration_cap_compute = self.explorable_compute_units * self.exploration_fraction
        self.seconds_used_exploration = 0.0
        self.seconds_used_verification = 0.0
        self.compute_used_exploration = 0.0
        self.compute_used_verification = 0.0
        self.expansions_count = 0
        self.contractions_count = 0
        self.algedonic_halted = False
        self.stopped_early_reason: str | None = None
        self.expanded_events: list[dict[str, Any]] = []
        self.contracted_events: list[dict[str, Any]] = []
        self.activated_nodes: list[str] = []
        self.skipped_nodes: list[dict[str, Any]] = []
        self.last_boed: dict[str, Any] | None = None
        self.last_sprt: dict[str, Any] | None = None
        self.reserve_protected = True
        self.total_budget_exceeded = False
        self.reserve_breach_reason: str | None = None
        self._last_selected_compute: dict[str, float] = {}

    @property
    def compute_used(self) -> float:
        return round(self.compute_used_exploration + self.compute_used_verification, 9)

    def remaining_total_seconds(self) -> float:
        used = self.seconds_used_exploration + self.seconds_used_verification
        return max(0.0, self.config.total_budget_seconds - used)

    def remaining_total_compute(self) -> float:
        used = self.compute_used_exploration + self.compute_used_verification
        return max(0.0, self.config.total_compute_units - used)

    def _spent_fraction(self) -> float:
        frac_s = (
            self.seconds_used_exploration / self.explorable_budget_seconds
            if self.explorable_budget_seconds > 0.0
            else 0.0
        )
        frac_c = (
            self.compute_used_exploration / self.explorable_compute_units
            if self.explorable_compute_units > 0.0
            else 0.0
        )
        return min(1.0, max(0.0, frac_s, frac_c))

    def _recompute_caps(self) -> None:
        self.exploration_fraction = min(1.0, max(0.0, self.exploration_fraction))
        self.exploration_cap_seconds = min(
            self.explorable_budget_seconds,
            self.explorable_budget_seconds * self.exploration_fraction,
        )
        self.exploration_cap_compute = min(
            self.explorable_compute_units,
            self.explorable_compute_units * self.exploration_fraction,
        )

    def _clamp_cap_to_spent(self) -> None:
        self.exploration_cap_seconds = min(self.exploration_cap_seconds, self.seconds_used_exploration)
        self.exploration_cap_compute = min(self.exploration_cap_compute, self.compute_used_exploration)
        self.exploration_fraction = self._spent_fraction()

    def _record_skip(self, bucket: list[dict[str, Any]], node_id: str, reason: str, **extra: Any) -> None:
        entry = {"node_id": node_id, "reason": reason, **extra}
        bucket.append(entry)
        self.skipped_nodes.append(entry)

    def _weights_copy(self) -> dict[str, float] | None:
        return dict(self.config.voi_weights) if self.config.voi_weights is not None else None

    def assess_signals(
        self,
        *,
        world_model_signals: Any = None,
        efference_residual: Mapping[str, Any] | None = None,
        residual_history: list[float] | tuple[float, ...] | None = None,
        boed_spec: Mapping[str, Any] | None = None,
        eig_observation: Mapping[str, Any] | int | float | None = None,
        sprt_spec: Mapping[str, Any] | None = None,
        decision_improvement_per_cost: int | float | None = None,
        stop_requested: bool = False,
    ) -> dict[str, Any]:
        """Evaluate safety/latch, contradiction/defeat expansion, and EIG/SPRT contraction."""
        stop_req = _require_bool(stop_requested, "stop_requested")
        wm = _to_mapping(world_model_signals, "world_model_signals")
        if efference_residual is not None and not isinstance(efference_residual, Mapping):
            raise CognitionError("efference_residual must be a mapping or None")
        if boed_spec is not None and not isinstance(boed_spec, Mapping):
            raise CognitionError("boed_spec must be a mapping or None")
        if sprt_spec is not None and not isinstance(sprt_spec, Mapping):
            raise CognitionError("sprt_spec must be a mapping or None")
        dec_imp = (
            None
            if decision_improvement_per_cost is None
            else _require_finite_real(decision_improvement_per_cost, "decision_improvement_per_cost")
        )

        # Priority 1a: VSM System 5 Algedonic survival bypass (gather ALL severities; never mask).
        sev_candidates: list[float] = []
        for src_label, src_map in (("efference_residual", efference_residual), ("world_model_signals", wm)):
            if src_map is None or "severity" not in src_map:
                continue
            raw_sev = src_map["severity"]
            if raw_sev is None:
                continue
            if type(raw_sev) not in (int, float):
                raise CognitionError(f"{src_label}.severity must be int or float (bool rejected, got {raw_sev!r})")
            try:
                sev_val = float(raw_sev)
            except OverflowError:
                sev_val = math.nan
            sev_candidates.append(sev_val)
        if any(not math.isfinite(v) for v in sev_candidates):
            severity = math.nan
        elif sev_candidates:
            severity = max(sev_candidates)
        else:
            severity = 0.0

        alg_signal = "stop_requested" if stop_req else "adaptive_economy_signal"
        if efference_residual is not None and efference_residual.get("signal"):
            alg_signal = str(efference_residual["signal"])
        algedonic = algedonic_survival_bypass(
            severity=severity,
            threshold=self.config.algedonic_severity_threshold,
            signal=alg_signal,
            stop_requested=stop_req,
        )
        if algedonic["triggered"]:
            self.algedonic_halted = True
            self.stopped_early_reason = "ALGEDONIC_BYPASS"
            self._clamp_cap_to_spent()
            self.contractions_count += 1
            event = {
                "action": "HALT_EXPLORATION",
                "reason": "ALGEDONIC_BYPASS",
                "stop_requested": stop_req,
                "severity": algedonic["severity"],
                "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                "new_cap_compute": round(self.exploration_cap_compute, 9),
            }
            self.contracted_events.append(event)
            return {
                "action": "HALT_EXPLORATION",
                "reasons": ["ALGEDONIC_BYPASS"],
                "algedonic": algedonic,
                "reserve_protected": self.reserve_protected,
                "authority_created": False,
            }

        # Sticky Priority 1a halt: subsequent calls cannot overwrite ALGEDONIC_BYPASS or emit CONTRACT/STOP_EARLY.
        if self.algedonic_halted or self.stopped_early_reason == "ALGEDONIC_BYPASS":
            self.algedonic_halted = True
            self.stopped_early_reason = "ALGEDONIC_BYPASS"
            return {
                "action": "HALT_EXPLORATION",
                "reasons": ["ALGEDONIC_BYPASS"],
                "sticky": True,
                "reserve_protected": self.reserve_protected,
                "authority_created": False,
            }

        # Priority 1b: 3A-Journal-Safe non-retry latch on unreadable/mismatched post-observation.
        if efference_residual is not None and "latched" in efference_residual and efference_residual["latched"] is not None:
            latched = _require_bool(efference_residual["latched"], "efference_residual.latched")
            if latched:
                self.stopped_early_reason = "EFFERENCE_UNREADABLE_LATCH"
                self._clamp_cap_to_spent()
                self.contractions_count += 1
                latch_code = efference_residual.get("latch_code") or "EFFERENCE_UNREADABLE_LATCH"
                event = {
                    "action": "LATCH_WAIT_ASK",
                    "reason": "EFFERENCE_UNREADABLE_LATCH",
                    "latch_code": str(latch_code),
                    "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                    "new_cap_compute": round(self.exploration_cap_compute, 9),
                }
                self.contracted_events.append(event)
                return {
                    "action": "LATCH_WAIT_ASK",
                    "reasons": ["EFFERENCE_UNREADABLE_LATCH"],
                    "latch_code": str(latch_code),
                    "reserve_protected": self.reserve_protected,
                    "authority_created": False,
                }

        # Sticky Priority 1b latch: subsequent calls cannot overwrite EFFERENCE_UNREADABLE_LATCH.
        if self.stopped_early_reason == "EFFERENCE_UNREADABLE_LATCH":
            return {
                "action": "LATCH_WAIT_ASK",
                "reasons": ["EFFERENCE_UNREADABLE_LATCH"],
                "sticky": True,
                "reserve_protected": self.reserve_protected,
                "authority_created": False,
            }

        # Priority 2: Contradiction, framing defeat, or residual anomaly spike (BEFORE stopping signals).
        wm_info = _analyze_world_model_signals(wm)
        expand_reasons: list[str] = list(wm_info["expand_reasons"])

        resid_norm: float | None = None
        if efference_residual is not None:
            e_cont = efference_residual.get("contradictions")
            if e_cont is not None:
                if not isinstance(e_cont, (list, tuple, set, Mapping)):
                    raise CognitionError("efference_residual.contradictions must be a collection")
                if len(e_cont) > 0:
                    expand_reasons.append("efference_contradictions")
            raw_norm = efference_residual.get("residual_norm")
            if raw_norm is not None:
                resid_norm = _require_finite_real(raw_norm, "efference_residual.residual_norm", low=0.0)
                if resid_norm > self.config.residual_expand_threshold:
                    expand_reasons.append("efference_residual_above_threshold")

        anomaly_gate: dict[str, Any] | None = None
        if residual_history is not None:
            if not isinstance(residual_history, (list, tuple)):
                raise CognitionError("residual_history must be a list or tuple of finite numbers")
            hist_vals = [_require_finite_real(v, "residual_history[]") for v in residual_history]
            if len(hist_vals) >= 3:
                anomaly_gate = iglewicz_hoaglin_gate(hist_vals, candidate=resid_norm)
                if anomaly_gate.get("flagged") is True:
                    expand_reasons.append("iglewicz_hoaglin_anomaly")

        if expand_reasons:
            suppressed_stopping = any(x is not None for x in (boed_spec, eig_observation, sprt_spec, dec_imp))
            if self.algedonic_halted or self.stopped_early_reason is not None:
                return {
                    "action": "HOLD_HALTED",
                    "reasons": expand_reasons,
                    "stopped_early_reason": self.stopped_early_reason,
                    "anomaly_gate": anomaly_gate,
                    "suppressed_stopping": suppressed_stopping,
                    "reserve_protected": self.reserve_protected,
                    "authority_created": False,
                }
            if self.expansions_count >= self.config.max_expansions:
                return {
                    "action": "HOLD_AT_MAX_EXPANSIONS",
                    "reasons": expand_reasons,
                    "anomaly_gate": anomaly_gate,
                    "suppressed_stopping": suppressed_stopping,
                    "reserve_protected": self.reserve_protected,
                    "authority_created": False,
                }
            if self.exploration_fraction >= 1.0:
                return {
                    "action": "HOLD_AT_CAP",
                    "reasons": expand_reasons,
                    "anomaly_gate": anomaly_gate,
                    "suppressed_stopping": suppressed_stopping,
                    "reserve_protected": self.reserve_protected,
                    "authority_created": False,
                }
            prev_frac = self.exploration_fraction
            self.exploration_fraction = min(1.0, self.exploration_fraction + self.config.expansion_step_fraction)
            self._recompute_caps()
            self.expansions_count += 1
            event = {
                "action": "EXPAND",
                "reasons": list(expand_reasons),
                "prev_fraction": round(prev_frac, 9),
                "new_fraction": round(self.exploration_fraction, 9),
                "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                "new_cap_compute": round(self.exploration_cap_compute, 9),
                "suppressed_stopping": suppressed_stopping,
            }
            self.expanded_events.append(event)
            return {
                "action": "EXPAND",
                "reasons": expand_reasons,
                "anomaly_gate": anomaly_gate,
                "suppressed_stopping": suppressed_stopping,
                "new_fraction": round(self.exploration_fraction, 9),
                "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                "new_cap_compute": round(self.exploration_cap_compute, 9),
                "reserve_protected": self.reserve_protected,
                "authority_created": False,
            }

        # Priority 3: Diminishing EIG / decision improvement or Wald SPRT early stopping.
        contract_reasons: list[str] = []
        dep_unavailable: list[str] = []
        boed_res: dict[str, Any] | None = None
        sprt_res: dict[str, Any] | None = None

        if boed_spec is not None:
            boed_res = boed_next_experiment(boed_spec.get("prior"), boed_spec.get("experiments"))
            self.last_boed = boed_res
            if boed_res.get("status") == "ANSWER":
                epc = float(boed_res["output"]["eig_per_cost"])
                if epc <= self.config.min_eig_per_cost:
                    contract_reasons.append("boed_low_eig_per_cost")
            elif boed_res.get("abstention_state") == "DEPENDENCY_UNAVAILABLE":
                dep_unavailable.append("boed_next_experiment")
        elif eig_observation is not None:
            if isinstance(eig_observation, Mapping):
                if "eig_per_cost" in eig_observation and eig_observation["eig_per_cost"] is not None:
                    epc = _require_finite_real(eig_observation["eig_per_cost"], "eig_observation.eig_per_cost", low=0.0)
                elif "eig_bits" in eig_observation and "cost" in eig_observation:
                    eig_b = _require_finite_real(eig_observation["eig_bits"], "eig_observation.eig_bits", low=0.0)
                    cost_v = _require_finite_real(eig_observation["cost"], "eig_observation.cost", low=0.0, strict_low=True)
                    epc = eig_b / cost_v
                else:
                    raise CognitionError("eig_observation mapping requires 'eig_per_cost' or ('eig_bits', 'cost')")
            else:
                epc = _require_finite_real(eig_observation, "eig_observation", low=0.0)
            if epc <= self.config.min_eig_per_cost:
                contract_reasons.append("low_eig_observation")

        if dec_imp is not None and dec_imp <= self.config.min_eig_per_cost:
            contract_reasons.append("low_decision_improvement_per_cost")

        if sprt_spec is not None:
            sprt_res = wald_sprt(
                sprt_spec.get("observations"),
                sprt_spec.get("p0", self.config.sprt_p0),
                sprt_spec.get("p1", self.config.sprt_p1),
                alpha=sprt_spec.get("alpha", self.config.sprt_alpha),
                beta=sprt_spec.get("beta", self.config.sprt_beta),
                sigma=sprt_spec.get("sigma"),
            )
            self.last_sprt = sprt_res
            if sprt_res.get("status") == "ANSWER":
                decision = sprt_res["output"]["decision"]
                if decision in ("ACCEPT_H0", "ACCEPT_H1"):
                    self.stopped_early_reason = f"WALD_SPRT_{decision}"
                    self._clamp_cap_to_spent()
                    self.contractions_count += 1
                    event = {
                        "action": "STOP_EARLY",
                        "reason": self.stopped_early_reason,
                        "sprt_decision": decision,
                        "stop_index": sprt_res["output"]["stop_index"],
                        "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                        "new_cap_compute": round(self.exploration_cap_compute, 9),
                    }
                    self.contracted_events.append(event)
                    return {
                        "action": "STOP_EARLY",
                        "reasons": [self.stopped_early_reason],
                        "boed": boed_res,
                        "sprt": sprt_res,
                        "reserve_protected": self.reserve_protected,
                        "authority_created": False,
                    }
            elif sprt_res.get("abstention_state") == "DEPENDENCY_UNAVAILABLE":
                dep_unavailable.append("wald_sprt")

        if contract_reasons:
            prev_frac = self.exploration_fraction
            floor_frac = self._spent_fraction()
            self.exploration_fraction = max(floor_frac, self.exploration_fraction - self.config.contraction_step_fraction)
            self._recompute_caps()
            self.exploration_cap_seconds = max(self.exploration_cap_seconds, self.seconds_used_exploration)
            self.exploration_cap_compute = max(self.exploration_cap_compute, self.compute_used_exploration)
            self.contractions_count += 1
            event = {
                "action": "CONTRACT",
                "reasons": list(contract_reasons),
                "prev_fraction": round(prev_frac, 9),
                "new_fraction": round(self.exploration_fraction, 9),
                "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                "new_cap_compute": round(self.exploration_cap_compute, 9),
            }
            self.contracted_events.append(event)
            out: dict[str, Any] = {
                "action": "CONTRACT",
                "reasons": contract_reasons,
                "boed": boed_res,
                "sprt": sprt_res,
                "new_fraction": round(self.exploration_fraction, 9),
                "new_cap_seconds": round(self.exploration_cap_seconds, 9),
                "new_cap_compute": round(self.exploration_cap_compute, 9),
                "reserve_protected": self.reserve_protected,
                "authority_created": False,
            }
            if dep_unavailable:
                out["abstention_state"] = "DEPENDENCY_UNAVAILABLE"
                out["dependency_unavailable"] = dep_unavailable
            return out

        out = {
            "action": "HOLD",
            "reasons": [],
            "boed": boed_res,
            "sprt": sprt_res,
            "reserve_protected": self.reserve_protected,
            "authority_created": False,
        }
        if dep_unavailable:
            out["abstention_state"] = "DEPENDENCY_UNAVAILABLE"
            out["dependency_unavailable"] = dep_unavailable
        return out

    def select_organelles(
        self,
        candidates: list[OrganelleCandidate] | tuple[OrganelleCandidate, ...],
        *,
        registry: Any = None,
        edges: tuple[tuple[str, str], ...] | list[tuple[str, str]] = (),
        declarative_ids: frozenset[str] = frozenset(),
    ) -> tuple[list[OrganelleCandidate], list[dict[str, Any]], list[tuple[str, str]], bool]:
        """Select eligible, non-dominated, VOI-positive organelles within reserve-safe caps."""
        if not isinstance(candidates, (list, tuple)):
            raise CognitionError("candidates must be a list or tuple of OrganelleCandidate")
        seen_ids: set[str] = set()
        for c in candidates:
            if not isinstance(c, OrganelleCandidate):
                raise CognitionError("all candidates must be OrganelleCandidate instances")
            if c.node_id in seen_ids:
                raise CognitionError(f"duplicate candidate node_id {c.node_id!r}")
            seen_ids.add(c.node_id)
        validated_edges = _validate_edges(edges)

        weights = self._weights_copy()
        selected_verify: list[OrganelleCandidate] = []
        eligible_optional: list[tuple[OrganelleCandidate, CognitiveCost, float]] = []
        skipped_this_call: list[dict[str, Any]] = []
        verification_unavailable = False

        # 1. Required verification nodes first: NEVER pruned for VOI, dominance, or halt,
        #    but still bounded against remaining total compute and seconds (and declarative
        #    verification reserves under halt/latch) so overruns fail closed.
        planned_ver_compute = 0.0
        planned_ver_seconds = 0.0
        rem_total_c = self.remaining_total_compute()
        rem_total_s = self.remaining_total_seconds()
        halted_for_declarative = (
            self.algedonic_halted or self.stopped_early_reason == "EFFERENCE_UNREADABLE_LATCH"
        )
        for c in sorted((x for x in candidates if x.required_verification), key=lambda x: x.node_id):
            cap_id = _resolve_candidate_capability(c, registry)
            if cap_id is not None:
                if registry is None:
                    self._record_skip(skipped_this_call, c.node_id, "verification_unusable:no_registry", capability_id=cap_id)
                    verification_unavailable = True
                    continue
                usable, why = registry.usable(cap_id)
                if not usable:
                    self._record_skip(skipped_this_call, c.node_id, f"verification_unusable:{why}", capability_id=cap_id)
                    verification_unavailable = True
                    continue
            elif type(c.operation_or_fn) is str:
                self._record_skip(skipped_this_call, c.node_id, "verification_unusable:unknown_operation")
                verification_unavailable = True
                continue
            cost_obj = _coerce_cost(c.estimated_cost)
            est_ver_compute = float(c.estimated_compute_units)
            est_ver_seconds = float(cost_obj.latency_ms) / 1000.0
            if (planned_ver_compute + est_ver_compute) > rem_total_c:
                self.reserve_protected = False
                self.total_budget_exceeded = True
                self.reserve_breach_reason = (
                    f"verification_reserve_exceeded: required verification node {c.node_id!r} "
                    f"({planned_ver_compute + est_ver_compute:.6f}) exceeds remaining total compute ({rem_total_c:.6f})"
                )
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "verification_reserve_exceeded",
                    estimated_compute_units=est_ver_compute,
                    remaining_total_compute=round(rem_total_c, 9),
                )
                verification_unavailable = True
                continue
            if (planned_ver_seconds + est_ver_seconds) > rem_total_s:
                self.reserve_protected = False
                self.total_budget_exceeded = True
                self.reserve_breach_reason = (
                    f"verification_reserve_exceeded: required verification node {c.node_id!r} "
                    f"({planned_ver_seconds + est_ver_seconds:.6f}s) exceeds remaining total seconds ({rem_total_s:.6f}s)"
                )
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "verification_reserve_exceeded",
                    estimated_seconds=round(est_ver_seconds, 9),
                    remaining_total_seconds=round(rem_total_s, 9),
                )
                verification_unavailable = True
                continue
            if c.node_id in declarative_ids and halted_for_declarative:
                total_decl_compute = self.compute_used_verification + planned_ver_compute + est_ver_compute
                if total_decl_compute > self.config.verification_reserve_compute:
                    self.reserve_protected = False
                    self.reserve_breach_reason = (
                        f"verification_reserve_exceeded: declarative verification node {c.node_id!r} "
                        f"({total_decl_compute:.6f}) exceeds verification reserve compute "
                        f"({self.config.verification_reserve_compute:.6f}) under {self.stopped_early_reason or 'ALGEDONIC_BYPASS'}"
                    )
                    self._record_skip(
                        skipped_this_call,
                        c.node_id,
                        "verification_reserve_exceeded",
                        estimated_compute_units=est_ver_compute,
                        verification_reserve_compute=round(self.config.verification_reserve_compute, 9),
                    )
                    verification_unavailable = True
                    continue
                total_decl_seconds = self.seconds_used_verification + planned_ver_seconds + est_ver_seconds
                if total_decl_seconds > self.config.verification_reserve_seconds:
                    self.reserve_protected = False
                    self.reserve_breach_reason = (
                        f"verification_reserve_exceeded: declarative verification node {c.node_id!r} "
                        f"({total_decl_seconds:.6f}s) exceeds verification reserve seconds "
                        f"({self.config.verification_reserve_seconds:.6f}s) under {self.stopped_early_reason or 'ALGEDONIC_BYPASS'}"
                    )
                    self._record_skip(
                        skipped_this_call,
                        c.node_id,
                        "verification_reserve_exceeded",
                        estimated_seconds=round(est_ver_seconds, 9),
                        verification_reserve_seconds=round(self.config.verification_reserve_seconds, 9),
                    )
                    verification_unavailable = True
                    continue
            evaluate_voi(
                c.expected_evsi,
                cost_obj,
                weights=weights,
                remaining_seconds=rem_total_s,
                verification_reserve_seconds=self.config.verification_reserve_seconds,
                required=True,
            )
            planned_ver_compute += est_ver_compute
            planned_ver_seconds += est_ver_seconds
            selected_verify.append(c)

        # 2. Optional nodes: halt/latch, registry eligibility, and individual VOI/reserve feasibility
        #    BEFORE dominance_group pruning so an infeasible node can never prune a feasible sibling.
        halted_reason = "ALGEDONIC_BYPASS" if self.algedonic_halted else self.stopped_early_reason
        required_compute_floor = max(self.config.verification_reserve_compute, planned_ver_compute)
        required_seconds_floor = max(self.config.verification_reserve_seconds, planned_ver_seconds)
        caps_exhausted = (
            self.exploration_fraction <= 0.0
            or self.exploration_cap_seconds <= 0.0
            or self.exploration_cap_compute <= 0.0
        )
        single_eff_remaining_s = min(
            self.remaining_total_seconds(),
            (self.exploration_cap_seconds - self.seconds_used_exploration) + self.config.verification_reserve_seconds,
        )
        for c in candidates:
            if c.required_verification:
                continue
            if halted_reason is not None:
                self._record_skip(skipped_this_call, c.node_id, f"halted:{halted_reason}")
                continue
            cap_id = _resolve_candidate_capability(c, registry)
            if cap_id is not None:
                if registry is None:
                    self._record_skip(skipped_this_call, c.node_id, "ineligible:no_registry", capability_id=cap_id)
                    continue
                usable, why = registry.usable(cap_id)
                if not usable:
                    self._record_skip(skipped_this_call, c.node_id, f"ineligible:{why}", capability_id=cap_id)
                    continue
            elif type(c.operation_or_fn) is str:
                self._record_skip(skipped_this_call, c.node_id, "ineligible:unknown_operation")
                continue
            if caps_exhausted:
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "verification_reserve_protected",
                    reason_detail="exploration_cap_exhausted",
                )
                continue
            cost_obj = _coerce_cost(c.estimated_cost)
            est_seconds = float(cost_obj.latency_ms) / 1000.0
            est_compute = float(c.estimated_compute_units)
            voi_single = evaluate_voi(
                c.expected_evsi,
                cost_obj,
                weights=weights,
                remaining_seconds=single_eff_remaining_s,
                verification_reserve_seconds=self.config.verification_reserve_seconds,
                required=False,
            )
            if not voi_single["run"]:
                reason = (
                    "verification_reserve_protected"
                    if (single_eff_remaining_s - est_seconds) < self.config.verification_reserve_seconds
                    else "non_positive_voi"
                )
                self._record_skip(skipped_this_call, c.node_id, reason, voi_reason=voi_single["reason"])
                continue
            if (self.remaining_total_seconds() - est_seconds) < required_seconds_floor:
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "verification_reserve_protected",
                    estimated_seconds=round(est_seconds, 9),
                    required_seconds_floor=round(required_seconds_floor, 9),
                )
                continue
            if (
                (self.compute_used_exploration + est_compute) > self.exploration_cap_compute
                or (self.remaining_total_compute() - est_compute) < required_compute_floor
            ):
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "compute_reserve_protected",
                    estimated_compute_units=est_compute,
                    exploration_cap_compute=round(self.exploration_cap_compute, 9),
                )
                continue
            total_cost = cost_obj.total(weights)
            eligible_optional.append((c, cost_obj, total_cost))

        # 3. Deterministic Pareto dominance pruning among individually feasible candidates.
        by_group: dict[str, list[tuple[OrganelleCandidate, CognitiveCost, float]]] = {}
        ungrouped: list[tuple[OrganelleCandidate, CognitiveCost, float]] = []
        for entry in eligible_optional:
            grp = entry[0].dominance_group
            if grp is None:
                ungrouped.append(entry)
            else:
                by_group.setdefault(grp, []).append(entry)

        non_dominated = list(ungrouped)
        for _grp, group_entries in sorted(by_group.items()):
            ordered_group = sorted(
                group_entries,
                key=lambda e: (-e[0].expected_evsi, e[2], e[0].estimated_compute_units, -e[0].expected_quality, e[0].node_id),
            )
            for i, (ca, _cost_a, tc_a) in enumerate(ordered_group):
                dominated_by: str | None = None
                for j, (cb, _cost_b, tc_b) in enumerate(ordered_group):
                    if i == j:
                        continue
                    if _strictly_dominates(
                        cb.expected_evsi, tc_b, cb.estimated_compute_units, cb.expected_quality, cb.node_id,
                        ca.expected_evsi, tc_a, ca.estimated_compute_units, ca.expected_quality, ca.node_id,
                    ):
                        dominated_by = cb.node_id
                        break
                if dominated_by is not None:
                    self._record_skip(skipped_this_call, ca.node_id, f"dominated_by:{dominated_by}")
                else:
                    non_dominated.append(ordered_group[i])

        # 4. Cumulative batch reserve enforcement (seconds AND compute, zero slack).
        non_dominated.sort(key=lambda e: (-(e[0].expected_evsi - e[2]), e[2], e[0].estimated_compute_units, e[0].node_id))
        planned_exp_seconds = 0.0
        planned_exp_compute = 0.0
        selected_optional: list[OrganelleCandidate] = []

        for c, cost_obj, _total_cost in non_dominated:
            est_seconds = float(cost_obj.latency_ms) / 1000.0
            est_compute = float(c.estimated_compute_units)
            rem_total_s = self.remaining_total_seconds() - planned_exp_seconds
            cap_plus_reserve_s = (
                self.exploration_cap_seconds - self.seconds_used_exploration - planned_exp_seconds
            ) + self.config.verification_reserve_seconds
            eff_remaining_s = min(rem_total_s, cap_plus_reserve_s)
            voi = evaluate_voi(
                c.expected_evsi,
                cost_obj,
                weights=weights,
                remaining_seconds=eff_remaining_s,
                verification_reserve_seconds=self.config.verification_reserve_seconds,
                required=False,
            )
            if not voi["run"]:
                reason = (
                    "verification_reserve_protected"
                    if (eff_remaining_s - est_seconds) < self.config.verification_reserve_seconds
                    else "non_positive_voi"
                )
                self._record_skip(skipped_this_call, c.node_id, reason, voi_reason=voi["reason"])
                continue
            if (self.remaining_total_seconds() - planned_exp_seconds - est_seconds) < required_seconds_floor:
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "verification_reserve_protected",
                    estimated_seconds=round(est_seconds, 9),
                    required_seconds_floor=round(required_seconds_floor, 9),
                )
                continue
            if (
                (self.compute_used_exploration + planned_exp_compute + est_compute) > self.exploration_cap_compute
                or (self.remaining_total_compute() - planned_exp_compute - est_compute) < required_compute_floor
            ):
                self._record_skip(
                    skipped_this_call,
                    c.node_id,
                    "compute_reserve_protected",
                    estimated_compute_units=est_compute,
                    exploration_cap_compute=round(self.exploration_cap_compute, 9),
                )
                continue
            selected_optional.append(c)
            planned_exp_seconds += est_seconds
            planned_exp_compute += est_compute

        # 5. Enforce MAX_TISSUE_NODES retaining required verification first.
        if len(selected_verify) > MAX_TISSUE_NODES:
            raise CognitionError(
                f"required verification node count ({len(selected_verify)}) exceeds MAX_TISSUE_NODES={MAX_TISSUE_NODES}"
            )
        opt_slots = MAX_TISSUE_NODES - len(selected_verify)
        kept_optional = selected_optional[:opt_slots]
        for dropped in selected_optional[opt_slots:]:
            self._record_skip(skipped_this_call, dropped.node_id, "max_tissue_nodes_cap")

        selected = selected_verify + kept_optional
        selected_ids = {c.node_id for c in selected}
        for c in selected:
            self._last_selected_compute[c.node_id] = float(c.estimated_compute_units)
        filtered_edges = [(src, dst) for src, dst in validated_edges if src in selected_ids and dst in selected_ids]
        return selected, skipped_this_call, filtered_edges, verification_unavailable

    def build_tissue_dag(
        self,
        tissue_id: str,
        selected: list[OrganelleCandidate] | tuple[OrganelleCandidate, ...],
        edges: list[tuple[str, str]] | tuple[tuple[str, str], ...] = (),
    ) -> TissueDAG:
        """Build a TissueDAG carrying VOI and verification-reserve metadata for run_tissue()."""
        nodes = tuple(
            TissueNode(
                node_id=c.node_id,
                stage_kind=c.stage_kind,
                operation_or_fn=c.operation_or_fn,
                inputs=c.inputs,
                requires_voi=(not c.required_verification),
                expected_evsi=c.expected_evsi,
                estimated_cost=_cost_to_dict(_coerce_cost(c.estimated_cost)),
                required_verification=c.required_verification,
                capability_id=c.capability_id,
            )
            for c in selected
        )
        return TissueDAG(tissue_id=tissue_id, nodes=nodes, edges=tuple(edges), authority_created=False)

    def record_execution(
        self,
        receipt: Mapping[str, Any],
        *,
        node_compute_map: Mapping[str, int | float] | None = None,
        verify_node_ids: frozenset[str] | set[str] = frozenset(),
    ) -> None:
        """Record actual per-node execution, latency, and compute while re-asserting reserve."""
        if not isinstance(receipt, Mapping):
            raise CognitionError("receipt must be a mapping")
        if node_compute_map is not None and not isinstance(node_compute_map, Mapping):
            raise CognitionError("node_compute_map must be a mapping or None")
        validated_compute: dict[str, float] = {}
        if node_compute_map is not None:
            for nid, cu in node_compute_map.items():
                validated_compute[_require_str(nid, "node_compute_map key")] = _require_finite_real(
                    cu, f"node_compute_map[{nid!r}]", low=0.0
                )

        for entry in receipt.get("node_receipts") or ():
            if not isinstance(entry, Mapping):
                continue
            nid = str(entry.get("node_id") or "")
            status = entry.get("status")
            is_verify = nid in verify_node_ids
            if status in ("EXECUTED", "ERROR"):
                raw_lat = entry.get("latency_ms", 0.0)
                lat_s = 0.0 if raw_lat is None else _require_finite_real(raw_lat, f"latency_ms[{nid!r}]", low=0.0) / 1000.0
                cu = validated_compute.get(nid, self._last_selected_compute.get(nid, 1.0))
                if is_verify:
                    self.seconds_used_verification += lat_s
                    self.compute_used_verification += cu
                else:
                    self.seconds_used_exploration += lat_s
                    self.compute_used_exploration += cu
                if status == "EXECUTED":
                    if nid and nid not in self.activated_nodes:
                        self.activated_nodes.append(nid)
                else:
                    self.skipped_nodes.append({"node_id": nid, "reason": f"error:{entry.get('error', 'unknown')}"})
            elif status in ("SKIPPED_BY_VOI", "SKIPPED_UNUSABLE", "BINDING_FAILED"):
                self.skipped_nodes.append({
                    "node_id": nid,
                    "reason": str(status).lower(),
                    "detail": entry.get("reason") or entry.get("missing_inputs"),
                })

        total_seconds_used = self.seconds_used_exploration + self.seconds_used_verification
        total_compute_used = self.compute_used_exploration + self.compute_used_verification
        exp_exceeded = (
            self.seconds_used_exploration > self.explorable_budget_seconds
            or self.compute_used_exploration > self.explorable_compute_units
        )
        tot_exceeded = (
            total_seconds_used > self.config.total_budget_seconds
            or total_compute_used > self.config.total_compute_units
        )
        if exp_exceeded or tot_exceeded:
            self.reserve_protected = False
            breach_parts: list[str] = []
            if exp_exceeded:
                breach_parts.append(
                    f"exploration spend exceeded explorable budget "
                    f"(seconds={self.seconds_used_exploration:.6f}/{self.explorable_budget_seconds:.6f}, "
                    f"compute={self.compute_used_exploration:.6f}/{self.explorable_compute_units:.6f})"
                )
            if tot_exceeded:
                self.total_budget_exceeded = True
                breach_parts.append(
                    f"total spend exceeded total budget "
                    f"(seconds={total_seconds_used:.6f}/{self.config.total_budget_seconds:.6f}, "
                    f"compute={total_compute_used:.6f}/{self.config.total_compute_units:.6f})"
                )
            self.reserve_breach_reason = "; ".join(breach_parts)

    def score_outcome(
        self,
        *,
        verified_accuracy: float,
        calibration_error: float,
        latency_ms: float,
        total_cost: float,
        max_latency_ms: float = 30000.0,
        max_cost: float = 1.0,
        weights: SuperiorityWeights | None = None,
        candidate_verified_gain: float | None = None,
        baseline_verified_gain: float | None = None,
        compute_units: float | None = None,
        baseline_compute_units: float | None = None,
        budget_tolerance_ratio: float = 0.25,
        authority_violations: int = 0,
        unseen: bool = False,
        comparable_budget: bool = False,
        baseline_provider_mode: str = "unconfigured",
        candidate_provider_mode: str = "unconfigured",
        baseline_label: str = "strongest_adequate_baseline",
        authority_created: bool = False,
        vepmc: int = 0,
    ) -> dict[str, Any]:
        """Delegate outcome scoring directly to W5-1 settlement functions."""
        tol = _require_finite_real(budget_tolerance_ratio, "budget_tolerance_ratio", low=0.0)
        if tol >= 1.0:
            raise CognitionError(f"budget_tolerance_ratio must be in [0.0, 1.0) (got {budget_tolerance_ratio!r})")
        sup = superiority_score(
            verified_accuracy,
            calibration_error,
            latency_ms,
            total_cost,
            max_latency_ms=max_latency_ms,
            max_cost=max_cost,
            weights=weights,
        )
        bm: dict[str, Any] | None = None
        if candidate_verified_gain is not None or baseline_verified_gain is not None:
            if candidate_verified_gain is None or baseline_verified_gain is None:
                raise CognitionError("both candidate_verified_gain and baseline_verified_gain are required")
            cu = self.compute_used if compute_units is None else compute_units
            bm = verified_mission_improvement_per_compute(
                candidate_verified_gain=candidate_verified_gain,
                baseline_verified_gain=baseline_verified_gain,
                compute_units=cu,
                authority_violations=authority_violations,
                unseen=unseen,
                comparable_budget=comparable_budget,
                baseline_provider_mode=baseline_provider_mode,
                candidate_provider_mode=candidate_provider_mode,
                baseline_label=baseline_label,
                baseline_compute_units=baseline_compute_units,
                budget_tolerance_ratio=tol,
                authority_created=authority_created,
                vepmc=vepmc,
            )
        auth_created = _require_bool(authority_created, "authority_created")
        return {
            "superiority": sup,
            "bottleneck_metric": bm,
            "authority_created": auth_created,
        }

    def telemetry(self) -> dict[str, Any]:
        """Return isolated deep-copied adaptive-economy telemetry snapshot."""
        return copy.deepcopy({
            "schema": ADAPTIVE_SUBSTRATE_SCHEMA,
            "expanded_events": self.expanded_events,
            "contracted_events": self.contracted_events,
            "activated_nodes": self.activated_nodes,
            "skipped_nodes": self.skipped_nodes,
            "reserve_protected": self.reserve_protected,
            "total_budget_exceeded": self.total_budget_exceeded,
            "reserve_breach_reason": self.reserve_breach_reason,
            "compute_used": self.compute_used,
            "compute_used_exploration": round(self.compute_used_exploration, 9),
            "compute_used_verification": round(self.compute_used_verification, 9),
            "seconds_used_exploration": round(self.seconds_used_exploration, 9),
            "seconds_used_verification": round(self.seconds_used_verification, 9),
            "exploration_fraction": round(self.exploration_fraction, 9),
            "exploration_cap_seconds": round(self.exploration_cap_seconds, 9),
            "exploration_cap_compute": round(self.exploration_cap_compute, 9),
            "explorable_budget_seconds": round(self.explorable_budget_seconds, 9),
            "explorable_compute_units": round(self.explorable_compute_units, 9),
            "verification_reserve_seconds": round(self.config.verification_reserve_seconds, 9),
            "verification_reserve_compute": round(self.config.verification_reserve_compute, 9),
            "expansions_count": self.expansions_count,
            "contractions_count": self.contractions_count,
            "algedonic_halted": self.algedonic_halted,
            "stopped_early_reason": self.stopped_early_reason,
            "authority_created": False,
        })


def _default_candidates_from_classification(classification: Mapping[str, Any]) -> list[OrganelleCandidate]:
    out: list[OrganelleCandidate] = []
    primary_op = classification.get("primary_operation")
    if type(primary_op) is str and primary_op in OPERATIONS:
        fam = OPERATIONS[primary_op][0]
        out.append(
            OrganelleCandidate(
                node_id="primary",
                stage_kind="solver",
                operation_or_fn=primary_op,
                capability_id=f"cognition.{fam}",
                expected_evsi=0.5,
                estimated_cost=CognitiveCost(cpu_seconds=0.1, latency_ms=50.0, monetary_cost_usd=0.0),
                estimated_compute_units=1.0,
                role="solve",
            )
        )
    return out


def _parse_candidate_list(raw: Any, label: str) -> list[OrganelleCandidate]:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise CognitionError(f"{label} must be a list or tuple")
    return [c if isinstance(c, OrganelleCandidate) else _candidate_from_dict(c) for c in raw]


def run_adaptive_substrate(
    request: Mapping[str, Any],
    *,
    classification: Mapping[str, Any],
    registry: Any,
    journal: Any = None,
    model_config: Any = None,
    caller_window: Any = None,
    shared_deadline: float | None = None,
    shared_compute_limit: int | None = None,
    economy_config: AdaptiveEconomyConfig | Mapping[str, Any] | None = None,
    candidates: list[OrganelleCandidate] | tuple[OrganelleCandidate, ...] | None = None,
    edges: list[tuple[str, str]] | tuple[tuple[str, str], ...] = (),
    reason_fn: Any = None,
) -> dict[str, Any]:
    """Execute bounded adaptive organelle selection and multi-round TissueDAG reasoning."""
    if not isinstance(request, Mapping):
        raise CognitionError("request must be a mapping")
    if not isinstance(classification, Mapping):
        raise CognitionError("classification must be a mapping")

    cfg = _coerce_config(economy_config if economy_config is not None else request.get("economy_config"))
    controller = AdaptiveEconomyController(cfg)
    pid = str(request.get("problem_id") or "adaptive-request")

    # Parse candidate pools strictly up front so invalid declarative callables fail closed immediately.
    declarative_node_ids: set[str] = set()
    if candidates is not None:
        if not isinstance(candidates, (list, tuple)) or any(not isinstance(c, OrganelleCandidate) for c in candidates):
            raise CognitionError("candidates must be a list or tuple of OrganelleCandidate instances")
        initial_pool = list(candidates)
    elif "candidate_nodes" in request and request["candidate_nodes"] is not None:
        raw_nodes = request["candidate_nodes"]
        if not isinstance(raw_nodes, (list, tuple)):
            raise CognitionError("candidate_nodes must be a list or tuple of mappings")
        initial_pool = [_candidate_from_dict(item) for item in raw_nodes]
        declarative_node_ids.update(c.node_id for c in initial_pool)
    else:
        initial_pool = _default_candidates_from_classification(classification)

    initial_ids = {c.node_id for c in initial_pool}
    raw_exp = request.get("expansion_candidates")
    expansion_pool = _parse_candidate_list(raw_exp, "expansion_candidates")
    if isinstance(raw_exp, (list, tuple)):
        for raw_item, parsed_item in zip(raw_exp, expansion_pool):
            if not isinstance(raw_item, OrganelleCandidate) and parsed_item.node_id not in initial_ids:
                declarative_node_ids.add(parsed_item.node_id)
    all_edges = _validate_edges(edges if edges else request.get("edges"))

    wm_raw_map = _to_mapping(request.get("world_model_signals"), "world_model_signals")
    sig = controller.assess_signals(
        world_model_signals=wm_raw_map,
        efference_residual=request.get("efference_residual"),
        residual_history=request.get("residual_history"),
        boed_spec=request.get("boed_spec"),
        eig_observation=request.get("eig_observation"),
        sprt_spec=request.get("sprt_spec"),
        decision_improvement_per_cost=request.get("decision_improvement_per_cost"),
        stop_requested=request.get("stop_requested", False),
    )
    signal_history = [sig]

    if isinstance(request.get("payload"), Mapping):
        payload = dict(request["payload"])
    else:
        payload = {k: v for k, v in request.items() if k not in _ADAPTIVE_META_KEYS}
        if "geometry" in payload and not isinstance(payload["geometry"], dict):
            cls_geom = classification.get("geometry")
            payload["geometry"] = dict(cls_geom) if isinstance(cls_geom, Mapping) else {}

    # Reject cross-round expansion_candidates referencing prior-round non-verify nodes cleanly before execution.
    initial_non_verify_ids = {c.node_id for c in initial_pool if not c.required_verification}
    expansion_ids = {ec.node_id for ec in expansion_pool}
    for ec in expansion_pool:
        for req_key in ec.inputs:
            if req_key in initial_non_verify_ids and req_key not in payload:
                raise CognitionError(
                    f"expansion candidate {ec.node_id!r} declares cross-round input {req_key!r} "
                    "from a prior-round non-verify node; supply input data via payload instead"
                )
    for src, dst in all_edges:
        if dst in expansion_ids and src in initial_non_verify_ids and src not in payload:
            raise CognitionError(
                f"expansion candidate edge ({src!r} -> {dst!r}) crosses rounds from non-verify node "
                f"{src!r}; supply input data via payload instead"
            )

    round_receipts: list[dict[str, Any]] = []
    all_dissent: list[dict[str, Any]] = []
    seen_dissent: set[str] = set()
    executed_non_verify: set[str] = set()
    all_verify_ids: set[str] = set()
    current_pool = list(initial_pool)
    verification_unavailable = False
    last_state: str | None = None
    max_rounds = 1 + cfg.max_expansions

    for round_idx in range(max_rounds):
        if round_idx == 0:
            round_candidates = current_pool
        else:
            seen_ids: set[str] = set()
            round_candidates = []
            for c in current_pool:
                if c.node_id in seen_ids:
                    continue
                if c.required_verification or c.node_id not in executed_non_verify:
                    round_candidates.append(c)
                    seen_ids.add(c.node_id)
            if not any(not c.required_verification for c in round_candidates):
                break

        selected, _skipped, round_edges, ver_unavail = controller.select_organelles(
            round_candidates,
            registry=registry,
            edges=all_edges,
            declarative_ids=frozenset(declarative_node_ids),
        )
        if ver_unavail:
            verification_unavailable = True
            last_state = "VERIFICATION_UNAVAILABLE"
            break
        if not selected:
            break
        if round_idx > 0 and not any(not c.required_verification and c.node_id not in executed_non_verify for c in selected):
            break

        dag = controller.build_tissue_dag(f"{pid}/r{round_idx}", selected, round_edges)
        eff_deadline = time.monotonic() + controller.remaining_total_seconds()
        if shared_deadline is not None:
            eff_deadline = min(eff_deadline, float(shared_deadline))

        receipt = run_tissue(
            dag,
            payload,
            registry=registry,
            journal=journal,
            model_config=model_config,
            caller_window=caller_window,
            shared_deadline=eff_deadline,
            shared_compute_limit=shared_compute_limit,
            reason_fn=reason_fn,
            voi_weights=controller._weights_copy(),
            verification_reserve_seconds=cfg.verification_reserve_seconds,
        )
        verify_ids = frozenset(c.node_id for c in selected if c.required_verification)
        all_verify_ids.update(verify_ids)
        controller.record_execution(receipt, verify_node_ids=verify_ids)
        round_receipts.append(receipt)
        last_state = str(receipt.get("state") or "")
        for nr in receipt.get("node_receipts") or ():
            if not isinstance(nr, Mapping):
                continue
            nid = str(nr.get("node_id") or "")
            if nid and nid not in verify_ids and nr.get("status") != "SKIPPED_BY_VOI":
                executed_non_verify.add(nid)

        for d_item in receipt.get("dissent") or ():
            key = canonical(d_item)
            if key not in seen_dissent:
                seen_dissent.add(key)
                all_dissent.append(d_item)

        # Bounded expansion round ONLY on dissent when not halted and budget/expansions remain.
        if (
            receipt.get("state") == "ANSWERED_WITH_DISSENT"
            and not controller.algedonic_halted
            and controller.stopped_early_reason is None
            and round_idx + 1 < max_rounds
            and controller.reserve_protected
        ):
            next_sig = controller.assess_signals(
                world_model_signals={
                    "model_status": "CONTESTED",
                    "contradictions": list(receipt.get("dissent") or ()),
                }
            )
            signal_history.append(next_sig)
            if next_sig["action"] != "EXPAND":
                break
            existing_ids = {c.node_id for c in current_pool}
            for ec in expansion_pool:
                if ec.node_id not in existing_ids:
                    current_pool.append(ec)
                    existing_ids.add(ec.node_id)
            continue
        break

    # Honest terminal status, epistemic state, and disposition (zero ANSWERED/SUPPORTED/recommend laundering).
    cls_geom = classification.get("geometry")
    eff_cc = cls_geom.get("consequence_class") if isinstance(cls_geom, Mapping) else None
    is_human_legal = bool(
        isinstance(cls_geom, Mapping)
        and (cls_geom.get("human_value_content") or cls_geom.get("legal_content"))
    )
    raw_base_disp = classification.get("disposition", "abstain")
    base_disp = raw_base_disp if type(raw_base_disp) is str and raw_base_disp in _DISPOSITION_RANK else "abstain"
    if eff_cc in ("financial", "irreversible") or is_human_legal:
        base_disp = _cap_disposition(base_disp, "handoff")

    wm_initial_info = _analyze_world_model_signals(wm_raw_map)
    initial_sig_reasons = list(signal_history[0].get("reasons") or ()) if signal_history else []
    initial_sig_expanded = bool(
        signal_history and signal_history[0].get("action") in ("EXPAND", "HOLD_AT_MAX_EXPANSIONS", "HOLD_AT_CAP")
    )
    wm_contradicted = wm_initial_info["contradicted"] or "world_model_status:CONTRADICTED" in initial_sig_reasons
    wm_unresolved = (
        wm_initial_info["contested_or_defeated"]
        or (
            initial_sig_expanded
            and any(r not in ("ALGEDONIC_BYPASS", "EFFERENCE_UNREADABLE_LATCH") for r in initial_sig_reasons)
        )
    )

    def _is_verify_node(nid: str, stage_kind: Any) -> bool:
        return nid in all_verify_ids or (
            type(stage_kind) is str and stage_kind.strip().lower() in _VERIFY_STAGE_KINDS
        )

    def _norm_upper_str(value: Any) -> str | None:
        return value.strip().upper() if type(value) is str else None

    def _node_is_refuted(out: Mapping[str, Any]) -> bool:
        if out.get("epistemic_state") == "CONTRADICTED":
            return True
        if out.get("abstention_state") in ("REFUTED", "CONTRADICTED"):
            return True
        if out.get("outcome_state") in ("REFUTED", "CONTRADICTED"):
            return True
        if out.get("status") in ("REFUTED", "CONTRADICTED"):
            return True
        if _norm_upper_str(out.get("verdict")) in _REFUTED_VERDICTS:
            return True
        ev = out.get("evaluator_result")
        if isinstance(ev, Mapping) and _norm_upper_str(ev.get("verdict")) in _REFUTED_VERDICTS:
            return True
        return False

    def _verify_output_is_refuted(out: Mapping[str, Any]) -> bool:
        out_payload = out.get("output")
        if not isinstance(out_payload, Mapping):
            return False
        if _norm_upper_str(out_payload.get("verdict")) in _REFUTED_OUTPUT_VERDICTS:
            return True
        if out_payload.get("safe") is False or out_payload.get("typable") is False:
            return True
        return False

    def _node_abstention_detail(out: Mapping[str, Any]) -> tuple[str | None, list[Any]]:
        missing_vals: list[Any] = []
        raw_miss = out.get("missing_information")
        if isinstance(raw_miss, (list, tuple)):
            missing_vals.extend(raw_miss)
        elif raw_miss is not None:
            missing_vals.append(raw_miss)
        abst_val = out.get("abstention_state")
        if abst_val not in (None, "", "NONE"):
            return str(abst_val), missing_vals
        outcome_val = out.get("outcome_state")
        if outcome_val in _ABSTAIN_OUTCOME_STATES:
            return str(outcome_val), missing_vals
        st_val = out.get("status")
        if st_val in _ABSTAIN_OUTCOME_STATES or st_val == "BINDING_FAILED":
            return str(st_val), missing_vals
        if out.get("epistemic_state") == "UNRESOLVED_ABSTAIN":
            return "UNRESOLVED_ABSTAIN", missing_vals
        top_verdict = _norm_upper_str(out.get("verdict"))
        if top_verdict in _NON_VERIFIED_VERDICTS:
            return top_verdict, missing_vals
        ev = out.get("evaluator_result")
        if isinstance(ev, Mapping):
            ev_verdict = _norm_upper_str(ev.get("verdict"))
            if ev_verdict in _NON_VERIFIED_VERDICTS:
                return ev_verdict, missing_vals
        if "output" in out and out["output"] is None:
            return "ABSTAIN", missing_vals
        return None, missing_vals

    all_node_receipts: list[Mapping[str, Any]] = []
    executed_receipts: list[Mapping[str, Any]] = []
    failed_receipts: list[Mapping[str, Any]] = []
    executed_non_verify_count = 0
    verify_refuted = False
    any_refuted = False
    verify_abstentions: list[str] = []
    non_verify_abstentions: list[str] = []
    collected_missing: list[Any] = []
    for r in round_receipts:
        per_out = r.get("per_node_outputs") or {}
        for nr in r.get("node_receipts") or ():
            if not isinstance(nr, Mapping):
                continue
            all_node_receipts.append(nr)
            nr_status = nr.get("status")
            nid = str(nr.get("node_id") or "")
            if nr_status in _FAILED_NODE_STATUSES:
                failed_receipts.append(nr)
            elif nr_status == "EXECUTED":
                executed_receipts.append(nr)
                is_ver = _is_verify_node(nid, nr.get("stage_kind"))
                if not is_ver:
                    executed_non_verify_count += 1
                node_out = per_out.get(nid)
                if isinstance(node_out, Mapping):
                    if _node_is_refuted(node_out) or (is_ver and _verify_output_is_refuted(node_out)):
                        any_refuted = True
                        if is_ver:
                            verify_refuted = True
                    abst_reason, miss_items = _node_abstention_detail(node_out)
                    if abst_reason is not None:
                        if is_ver:
                            verify_abstentions.append(abst_reason)
                        else:
                            non_verify_abstentions.append(abst_reason)
                    collected_missing.extend(miss_items)

    def _cap_deficit_disp() -> str:
        if classification.get("route_key") == "capability_deficit" and classification.get("origin") != "abstain":
            if eff_cc in ("financial", "irreversible") or is_human_legal:
                return "handoff"
            return "bounded_test"
        return base_disp

    abstention_state = "NONE"
    if not controller.reserve_protected:
        status = "ABSTAIN"
        abstention_state = "RESERVE_BREACHED"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif controller.algedonic_halted:
        status = "HALTED"
        abstention_state = "ALGEDONIC_BYPASS"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "handoff"
    elif controller.stopped_early_reason == "EFFERENCE_UNREADABLE_LATCH":
        status = "WAIT_ASK"
        abstention_state = "EFFERENCE_UNREADABLE_LATCH"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "handoff"
    elif verification_unavailable or last_state in ("VERIFICATION_UNAVAILABLE", "VERIFICATION_FAILED", "BINDING_FAILED"):
        status = "ABSTAIN"
        abstention_state = "VERIFICATION_UNAVAILABLE" if verification_unavailable else str(last_state)
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif not round_receipts:
        status = "ABSTAIN"
        abstention_state = controller.stopped_early_reason or "NO_ELIGIBLE_ORGANELLES"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif failed_receipts:
        status = "FAILED"
        abstention_state = str(failed_receipts[0].get("status") or "FAILED")
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif not executed_receipts:
        status = "ABSTAIN"
        if any(nr.get("status") == "SKIPPED_BY_VOI" for nr in all_node_receipts):
            abstention_state = "SKIPPED_BY_VOI"
        else:
            abstention_state = controller.stopped_early_reason or "NO_ELIGIBLE_ORGANELLES"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif verify_refuted:
        status = "CONTRADICTED"
        abstention_state = "REFUTED"
        epistemic_state = "CONTRADICTED"
        disposition = "abstain"
    elif wm_contradicted:
        status = "CONTRADICTED"
        abstention_state = "WORLD_MODEL_CONTRADICTED"
        epistemic_state = "CONTRADICTED"
        disposition = "abstain"
    elif verify_abstentions:
        status = "ABSTAIN"
        if "HUMAN_REVIEW_REQUIRED" in verify_abstentions:
            abstention_state = "HUMAN_REVIEW_REQUIRED"
            disposition = "handoff"
        else:
            abstention_state = verify_abstentions[0]
            disposition = "abstain"
        epistemic_state = "UNRESOLVED_ABSTAIN"
    elif all_dissent or last_state == "ANSWERED_WITH_DISSENT":
        status = "ANSWERED_WITH_DISSENT"
        abstention_state = "NONE"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = _cap_disposition("bounded_test", _cap_deficit_disp())
    elif any_refuted:
        status = "CONTRADICTED"
        abstention_state = "REFUTED"
        epistemic_state = "CONTRADICTED"
        disposition = "abstain"
    elif executed_non_verify_count == 0:
        status = "ABSTAIN"
        abstention_state = controller.stopped_early_reason or "NO_SOLVE_EXECUTED"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif non_verify_abstentions:
        status = "ABSTAIN"
        abstention_state = non_verify_abstentions[0]
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"
    elif last_state == "ANSWERED":
        if wm_unresolved:
            status = "ANSWERED"
            abstention_state = "UNRESOLVED_ABSTAIN"
            epistemic_state = "UNRESOLVED_ABSTAIN"
            disposition = _cap_disposition("bounded_test", _cap_deficit_disp())
        else:
            status = "ANSWERED"
            epistemic_state = "SUPPORTED"
            disposition = _cap_deficit_disp()
    else:
        status = last_state or "ABSTAIN"
        abstention_state = "UNRESOLVED_ABSTAIN"
        epistemic_state = "UNRESOLVED_ABSTAIN"
        disposition = "abstain"

    outcome_score: dict[str, Any] | None = None
    if request.get("outcome_metrics") is not None:
        om = request["outcome_metrics"]
        if not isinstance(om, Mapping):
            raise CognitionError("outcome_metrics must be a mapping")
        if any(type(k) is not str for k in om):
            raise CognitionError("outcome_metrics keys must be strict strings")
        unknown_om = set(om) - _OUTCOME_METRICS_KEYS
        if unknown_om:
            raise CognitionError(f"unknown outcome_metrics keys: {sorted(unknown_om)}")
        missing_om = _REQUIRED_OUTCOME_METRICS_KEYS - set(om)
        if missing_om:
            raise CognitionError(f"missing required outcome_metrics keys: {sorted(missing_om)}")
        outcome_score = controller.score_outcome(**dict(om))

    result = {
        "schema": ADAPTIVE_SUBSTRATE_SCHEMA,
        "status": status,
        "abstention_state": abstention_state,
        "epistemic_state": epistemic_state,
        "disposition": disposition,
        "classification": dict(classification),
        "receipt": round_receipts[-1] if round_receipts else None,
        "round_receipts": round_receipts,
        "rounds": len(round_receipts),
        "dissent": all_dissent,
        "signal_history": signal_history,
        "outcome_score": outcome_score,
        "telemetry": controller.telemetry(),
        "authority_created": False,
        "execution_authority": "none",
    }
    if collected_missing:
        result["missing_information"] = collected_missing
    return result


__all__ = [
    "ADAPTIVE_SUBSTRATE_SCHEMA",
    "AdaptiveEconomyConfig",
    "AdaptiveEconomyController",
    "OrganelleCandidate",
    "run_adaptive_substrate",
]
