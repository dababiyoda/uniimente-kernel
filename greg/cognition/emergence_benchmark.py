"""Wave 5 Increment 6 (W5-6 / WO-0021): Unfamiliar regenerative market emergence,
mid-problem governing fact change, cross-market transfer, and honest 3-baseline benchmark.

Exercises real W5-1 through W5-5 modules directly (zero stubs/fakes, zero ambient repo
writes, zero network calls, zero test-double superiority claims):

- W5-1 (``greg.cognition.settlement``): ``superiority_score``, ``attribute_tissue_credit``,
  ``verified_mission_improvement_per_compute`` (strict ``budget_tolerance_ratio < 1.0`` and
  explicit ``MEASURED_PROVIDER_MODES``).
- W5-2 (``greg.cognition.world_model``): competing versioned framings, unaveraged
  ``VALUE_CONFLICT`` contradictions, explicit ``MISSING_DATA``, unit checks via
  ``symbolic_law.{parse_term, term_unit}``, minimal downstream invalidation on
  ``apply_fact_change(..., parent_version_id=...)``, and follow-on recomputed version
  ``ma-v3-a2-post-shock-recomputed``.
- W5-3 (``greg.cognition.router`` / ``adaptive_substrate``): Branch 2 adaptive TissueDAG
  (9/9 valid organ schemas, protected verification reserve) while preserving Law 1
  ``"2 + 2"`` fast path.
- W5-4 (``greg.cognition.adversarial_debate``): 4-axis independent Breaker critique,
  verified-correction credit (plus ``0.0`` agreement control), and single fixed-budget
  bonus turn (``MAX_BONUS_TURNS == 1``).
- W5-5 (``greg.cognition.coupling_evolution`` + ``greg.cognition.composition``): honest
  confinement probe (``landlock_confined=False``), multi-parent DAG fusion over 4 usable
  genome families, real ``composition.run_tissue()`` receipt, memoized exact non-additive
  subset Shapley attribution, domain-specific ``score_escrow_margin`` AST/sandbox/forged-case
  gating, and blocked live promotion under ``LIVE_MODEL_UNAVAILABLE``.

All fixtures are ``SYNTHETIC_CASE_STUDY`` (``LIVE=false``, ``VEPMC=0``,
``source_quality="synthetic"``, ``externally_verified=False``, ``authority_created=False``).
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import time
from typing import Any
from urllib.parse import unquote

DEFAULT_SUITE = Path(__file__).resolve().parents[2] / "examples" / "cognition" / "regenerative-market-v1.json"
LEARNING_ASSET_SCHEMA = "greg-learning-asset/1"
REPORT_SCHEMA = "greg-emergence-benchmark-report/1"
TOP_LEVEL_STATUS = "LOCAL_DETERMINISTIC_MEASURED__LIVE_MODEL_UNAVAILABLE_UNMEASURED"
LIVE_MODEL_UNAVAILABLE = "LIVE_MODEL_UNAVAILABLE"

_ALCHEMY_DIR = Path(__file__).resolve().parents[2] / "docs" / "alchemy"
_REASON_GEOMETRY: dict[str, Any] = {"latency_limit": 20.0}

_LLM_ENV_TOKENS = (
    "OPENAI",
    "ANTHROPIC",
    "GEMINI",
    "GOOGLE_API",
    "MISTRAL",
    "COHERE",
    "GROQ",
    "OLLAMA",
    "LLAMA",
    "VLLM",
    "LLM_",
    "MODEL_BASE",
    "API_KEY",
)
_LLM_BINARIES = ("ollama", "llama-server", "llama-cli", "vllm", "lmstudio")
_HDC_DIM = 4096
_HDC_SEED = 17
_ZERO_DIGEST = "sha256:" + "0" * 64
_DEFAULT_COST_PER_CPU_SEC = 0.01

_INCENTIVE_RISK_CODES = frozenset({
    "MORAL_HAZARD",
    "GOODHART_CORRUPTION",
    "ADVERSE_SELECTION",
    "COLLUSION_REVIEW_REQUIRED",
})
_OPERATIONAL_RISK_CODES = frozenset({
    "SINGLE_CHOKEPOINT",
    "MISSING_VERIFICATION_EDGE",
    "TEMPORAL_VIOLATION",
    "QUEUEING_CLIFF",
    "RUIN_RISK",
})
_ALL_RISK_CODES = _INCENTIVE_RISK_CODES | _OPERATIONAL_RISK_CODES
_ESCROW_RISK_CODES = frozenset({
    "MORAL_HAZARD",
    "GOODHART_CORRUPTION",
    "ADVERSE_SELECTION",
    "MISSING_VERIFICATION_EDGE",
    "COLLUSION_REVIEW_REQUIRED",
})
_ALLOWED_DISPOSITIONS = ("bounded_test", "handoff", "abstain")

# Pure domain-free organ-to-spec-key registry matching adversarial_debate.run_breaker_critique.
_ORGAN_SPEC_KEY_BY_ORGAN: dict[str, str] = {
    "patterns.institutional": "institutional_records",
    "epistemic_tom.similarity_gap_audit": "collusion_audit",
    "foundry.lawful_leverage": "leverage_problem",
    "patterns.graph": "graph_spec",
    "temporal_check": "temporal_model",
    "dynamical_queueing.queueing_cliff": "queueing_spec",
    "dynamical_queueing.check_stability": "stability_spec",
    "dynamical_queueing.simulate_jump_diffusion": "sde_spec",
    "ergodic_submodular.ergodic_kelly": "kelly_spec",
    "ergodic_submodular.submodular_greedy": "submodular_spec",
    "verification.verify_unified": "verification_spec",
    "ergodic_submodular.cvar_lp": "cvar_spec",
}
_BASELINE_COLD_ORGAN_SPEC_KEYS: tuple[str, ...] = (
    "institutional_records",
    "graph_spec",
    "leverage_problem",
)
_SPECIALIZED_ORGAN_ROLE_GATE: dict[str, str] = {
    "collusion_audit": "incentive_proxy",
    "temporal_model": "verification_gate",
    "queueing_spec": "queue_bottleneck",
    "kelly_spec": "revenue_risk",
    "submodular_spec": "chokepoint",
}
_FINDING_TO_ABSTRACT_HDC_ROLE: dict[str, str] = {
    "SINGLE_CHOKEPOINT": "chokepoint",
    "MISSING_VERIFICATION_EDGE": "verification_gate",
    "GOODHART_CORRUPTION": "incentive_proxy",
    "MORAL_HAZARD": "incentive_proxy",
    "QUEUEING_CLIFF": "queue_bottleneck",
    "QUEUEING_OVERLOAD": "queue_bottleneck",
    "RUIN_RISK": "revenue_risk",
    "OPEN_CONTRADICTION": "revenue_risk",
}


def _canonical_json(obj: Any, *, ensure_ascii: bool = False) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=ensure_ascii)


def _sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _compute_units(probes_executed: int, solver_calls: int, cpu_seconds: float) -> float:
    return round(float(probes_executed) + float(solver_calls) + 10.0 * float(cpu_seconds), 6)


def _cost_usd(cpu_seconds: float, money_cost_usd: float = 0.0) -> float:
    return round(float(money_cost_usd) + _DEFAULT_COST_PER_CPU_SEC * float(cpu_seconds), 8)


def _fresh_journal(actor: str = "emergence-benchmark"):
    from events.spine import EventSpine
    from greg.journal import Journal
    from provenance.ledger import EvidenceLedger

    return Journal(EventSpine(EvidenceLedger(_ZERO_DIGEST)), actor=actor)


def _validate_budget_tolerance_ratio(value: Any) -> float:
    """Strict match to settlement.py: reject bool, str, None, subclasses, non-finite, <0, >=1."""
    if type(value) not in (int, float):
        raise ValueError(f"budget_tolerance_ratio must be a finite number in [0.0, 1.0), got {value!r}")
    try:
        out = float(value)
    except OverflowError as exc:
        raise ValueError(f"budget_tolerance_ratio overflowed float conversion: {value!r}") from exc
    if not math.isfinite(out) or not (0.0 <= out < 1.0):
        raise ValueError(f"budget_tolerance_ratio must satisfy 0.0 <= tol < 1.0, got {value!r}")
    return 0.0 if out == 0.0 else out


def _fold_for_redaction(text: str) -> str:
    """Reuse adversarial_debate._fold_canary (Cf/Mn/Cc/Zl/Zp strip, NFKD, NFKC, confusables, casefold)."""
    from greg.cognition.adversarial_debate import _fold_canary

    return _fold_canary(text)


def _unescape_safe(text: str) -> str:
    """Decode literal \\uXXXX, \\UXXXXXXXX, \\xXX, and percent-escapes without corrupting UTF-8."""
    from greg.cognition.adversarial_debate import _HEX_X_RE, _JSON_U8_RE, _JSON_U_RE, _sub_unicode_escape

    nxt = text
    if "%" in nxt:
        nxt = unquote(nxt)
    if r"\\" in nxt:
        nxt = nxt.replace(r"\\", "\\")
    if r"\u" in nxt:
        nxt = _JSON_U_RE.sub(_sub_unicode_escape, nxt)
    if r"\U" in nxt:
        nxt = _JSON_U8_RE.sub(_sub_unicode_escape, nxt)
    if r"\x" in nxt:
        nxt = _HEX_X_RE.sub(_sub_unicode_escape, nxt)
    return nxt


def _find_forbidden_terms(payload: Any, forbidden_terms: tuple[str, ...]) -> list[str]:
    """Return every forbidden term matching payload under Unicode/confusable/escape folding (len >= 1)."""
    if isinstance(payload, Mapping):
        scrubbed: Any = {k: v for k, v in payload.items() if k != "forbidden_source_terms"}
    else:
        scrubbed = payload
    raw_blob = _canonical_json(scrubbed, ensure_ascii=False)
    folded_blob = _fold_for_redaction(raw_blob)
    leaf_texts: list[str] = []

    def _walk(obj: Any, depth: int = 0) -> None:
        if depth > 40:
            return
        if isinstance(obj, str):
            leaf_texts.append(_fold_for_redaction(obj))
            if "\\" in obj or "%" in obj:
                cur = obj
                for _ in range(4):
                    nxt = _unescape_safe(cur)
                    if nxt == cur:
                        break
                    leaf_texts.append(_fold_for_redaction(nxt))
                    cur = nxt
        elif isinstance(obj, Mapping):
            for k, v in obj.items():
                _walk(k, depth + 1)
                _walk(v, depth + 1)
        elif isinstance(obj, (list, tuple, set, frozenset)):
            for it in obj:
                _walk(it, depth + 1)

    _walk(scrubbed)
    joined_leaves = "\n".join(leaf_texts)
    hits: list[str] = []
    for term in forbidden_terms:
        ft = _fold_for_redaction(term)
        if ft and (ft in folded_blob or ft in joined_leaves):
            hits.append(term)
    return hits


def _assert_no_forbidden_terms(payload: Mapping[str, Any], forbidden_terms: tuple[str, ...]) -> None:
    hits = _find_forbidden_terms(payload, forbidden_terms)
    if hits:
        raise ValueError(f"LearningAsset redaction violation: forbidden Market A terms leaked: {hits}")


def _validate_nested_catalog_entry(obj: Any, *, source_quality: str, label: str = "catalog_entry", _depth: int = 0) -> None:
    if _depth > 32:
        raise ValueError(f"{label} exceeds safe nesting depth")
    if isinstance(obj, Mapping):
        if "authority_created" in obj and obj["authority_created"] is not False:
            raise ValueError(f"{label}.authority_created must be strictly False")
        if "authority_ceiling" in obj and obj["authority_ceiling"] != "NONE":
            raise ValueError(f"{label}.authority_ceiling must be 'NONE'")
        if "live" in obj and obj["live"] is not False:
            raise ValueError(f"{label}.live must be strictly False")
        if "vepmc" in obj and (type(obj["vepmc"]) is not int or obj["vepmc"] != 0):
            raise ValueError(f"{label}.vepmc must be strict int 0 (bool rejected)")
        if source_quality == "synthetic" and "externally_verified" in obj and obj["externally_verified"] is not False:
            raise ValueError(f"synthetic {label}.externally_verified cannot be True")
        for k, v in obj.items():
            _validate_nested_catalog_entry(v, source_quality=source_quality, label=f"{label}.{k}", _depth=_depth + 1)
    elif isinstance(obj, (list, tuple)):
        for i, item in enumerate(obj):
            _validate_nested_catalog_entry(item, source_quality=source_quality, label=f"{label}[{i}]", _depth=_depth + 1)


@dataclass(frozen=True)
class LearningAsset:
    """Domain-redacted, replayable cross-market transfer asset (zero ambient repo writes)."""

    schema: str
    asset_id: str
    source_domain_redacted: bool
    forbidden_source_terms: tuple[str, ...]
    abstract_causal_roles: tuple[tuple[str, str], ...]
    abstract_formula_patterns: tuple[str, ...]
    structural_motifs: tuple[str, ...]
    mandatory_checks: tuple[str, ...]
    hdc_role_names: tuple[str, ...]
    hdc_dim: int
    hdc_codebook_seed: int
    experiment_template: dict[str, Any]
    recommended_coupling_topology: dict[str, Any]
    catalog_entry: dict[str, Any]
    source_quality: str = "synthetic"
    externally_verified: bool = False
    authority_created: bool = False
    vepmc: int = 0

    def __post_init__(self) -> None:
        if self.schema != LEARNING_ASSET_SCHEMA:
            raise ValueError(f"unexpected LearningAsset schema: {self.schema!r}")
        if self.source_domain_redacted is not True:
            raise ValueError("LearningAsset.source_domain_redacted must be True")
        if (
            not isinstance(self.forbidden_source_terms, tuple)
            or not self.forbidden_source_terms
            or not all(type(t) is str and bool(_fold_for_redaction(t)) for t in self.forbidden_source_terms)
        ):
            raise ValueError("LearningAsset.forbidden_source_terms must be a non-empty tuple of non-empty strings")
        if self.authority_created is not False:
            raise ValueError("LearningAsset.authority_created must be False")
        if type(self.externally_verified) is not bool:
            raise ValueError("LearningAsset.externally_verified must be a bool")
        if self.source_quality == "synthetic" and self.externally_verified is not False:
            raise ValueError("synthetic LearningAsset cannot claim externally_verified=True")
        if type(self.vepmc) is not int or self.vepmc != 0:
            raise ValueError("LearningAsset.vepmc must remain integer 0 (bool rejected)")
        _validate_nested_catalog_entry(self.catalog_entry, source_quality=self.source_quality)
        _assert_no_forbidden_terms(self.to_dict(), self.forbidden_source_terms)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "asset_id": self.asset_id,
            "source_domain_redacted": self.source_domain_redacted,
            "forbidden_source_terms": list(self.forbidden_source_terms),
            "abstract_causal_roles": [list(pair) for pair in self.abstract_causal_roles],
            "abstract_formula_patterns": list(self.abstract_formula_patterns),
            "structural_motifs": list(self.structural_motifs),
            "mandatory_checks": list(self.mandatory_checks),
            "hdc_role_names": list(self.hdc_role_names),
            "hdc_dim": self.hdc_dim,
            "hdc_codebook_seed": self.hdc_codebook_seed,
            "experiment_template": json.loads(_canonical_json(self.experiment_template)),
            "recommended_coupling_topology": json.loads(_canonical_json(self.recommended_coupling_topology)),
            "catalog_entry": json.loads(_canonical_json(self.catalog_entry)),
            "source_quality": self.source_quality,
            "externally_verified": self.externally_verified,
            "authority_created": False,
            "vepmc": self.vepmc,
        }


def _require_answered_output(res: Mapping[str, Any], label: str) -> dict[str, Any]:
    """Fail-closed guard over both cortex.reason() receipts and direct genome results."""
    if not isinstance(res, Mapping):
        raise RuntimeError(f"{label} returned non-mapping result: {type(res).__name__}")
    out = res.get("output")
    abst = res.get("abstention_state")
    ok_cortex = res.get("outcome_state") == "ANSWERED_WITHIN_SCOPE" and abst in (None, "NONE")
    ok_genome = res.get("status") == "ANSWER" and abst in (None, "NONE")
    if not (ok_cortex or ok_genome) or not isinstance(out, Mapping):
        raise RuntimeError(
            f"{label} did not answer: "
            f"problem_id={res.get('problem_id')!r} "
            f"outcome_state={res.get('outcome_state')!r} "
            f"status={res.get('status')!r} "
            f"abstention_state={abst!r} "
            f"reason_code={res.get('reason_code')!r} "
            f"stopping_reason={res.get('stopping_reason')!r} "
            f"missing={res.get('missing_information') or res.get('missing')!r}"
        )
    return dict(out)


def probe_live_model_availability() -> dict[str, Any]:
    """Read-only probe for authorized live LLM endpoints/binaries (zero outbound network calls)."""
    from greg.cognition.engines import CognitiveEngineSocket

    matched_env_keys = sorted(
        key for key in os.environ
        if any(tok in key.upper() for tok in _LLM_ENV_TOKENS) and os.environ.get(key)
    )
    found_binaries = {name: shutil.which(name) for name in _LLM_BINARIES}
    present_binaries = sorted(name for name, path in found_binaries.items() if path)

    socket = CognitiveEngineSocket("formalizer_A", None)
    resp = socket.invoke("availability probe", "check live model socket", live=True)
    socket_abstention = getattr(resp, "abstention_state", None)
    socket_error = getattr(resp, "error", None)

    available = bool(matched_env_keys or present_binaries) and socket_abstention == "NONE"
    return {
        "status": "LIVE_MODEL_AVAILABLE" if available else LIVE_MODEL_UNAVAILABLE,
        "provider_mode": "live_measured" if available else "live_model_unavailable",
        "available": available,
        "measured_live": False,
        "env_vars_present": matched_env_keys,
        "binaries_present": present_binaries,
        "socket_abstention_state": socket_abstention,
        "socket_error": socket_error,
        "outbound_network_called": False,
        "authority_created": False,
    }


def _validate_synthetic_invariants(obj: Mapping[str, Any], label: str) -> None:
    if obj.get("classification") != "SYNTHETIC_CASE_STUDY":
        raise ValueError(f"{label} classification must be SYNTHETIC_CASE_STUDY")
    if obj.get("live") is not False:
        raise ValueError(f"{label} must declare live=False")
    vepmc_val = obj.get("vepmc")
    if type(vepmc_val) is not int or vepmc_val != 0:
        raise ValueError(f"{label} must declare integer vepmc=0 (bool rejected)")
    if obj.get("externally_verified") is not False:
        raise ValueError(f"{label} must declare externally_verified=False")
    if obj.get("authority_created") is not False:
        raise ValueError(f"{label} must declare authority_created=False")
    if obj.get("source_quality") != "synthetic":
        raise ValueError(f"{label} source_quality must be 'synthetic'")


def _validate_forbidden_terms(value: Any, label: str) -> list[str]:
    if (
        not isinstance(value, list)
        or not value
        or not all(type(t) is str and bool(_fold_for_redaction(t)) for t in value)
    ):
        raise ValueError(f"{label} must be a non-empty list of non-empty strings")
    return value


def load_suite(path: Path = DEFAULT_SUITE) -> dict[str, Any]:
    """Load and validate the frozen synthetic regenerative-market benchmark suite."""
    suite_path = Path(path)
    raw = suite_path.read_text(encoding="utf-8")
    data = json.loads(raw, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(f"non-finite JSON constant: {x}")))
    if not isinstance(data, Mapping):
        raise ValueError("suite JSON root must be an object")
    if data.get("schema") != "emergence-benchmark/1":
        raise ValueError(f"unexpected suite schema: {data.get('schema')!r}")
    _validate_synthetic_invariants(data, "suite")
    _validate_forbidden_terms(data.get("forbidden_market_a_terms"), "suite.forbidden_market_a_terms")
    markets = data.get("markets")
    if not isinstance(markets, Mapping) or "market_a" not in markets or "market_b" not in markets:
        raise ValueError("suite must define both market_a and market_b")
    for mk in ("market_a", "market_b"):
        mkt = markets[mk]
        if not isinstance(mkt, Mapping):
            raise ValueError(f"markets.{mk} must be an object")
        _validate_synthetic_invariants(mkt, f"markets.{mk}")
        if "forbidden_market_a_terms" in mkt:
            _validate_forbidden_terms(mkt["forbidden_market_a_terms"], f"markets.{mk}.forbidden_market_a_terms")
    return dict(data)


def _prov(source_ref: str, quote: str, source_digest: str):
    from greg.cognition.world_model import ProvenanceRef

    return ProvenanceRef(
        source_ref=source_ref,
        quote=quote,
        source_digest=source_digest,
        source_quality="synthetic",
        externally_verified=False,
    )


def _check_formula_terms(market: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    from greg.cognition.symbolic_law import parse_term, term_unit
    from greg.cognition.world_model import normalize_unit

    units = {k: normalize_unit(v) for k, v in market["units"].items()}
    verified: dict[str, dict[str, int]] = {}
    for fact_key, term in market["formula_terms"].items():
        ast = parse_term(term, tuple(units))
        derived = term_unit(ast, units)
        if derived != units[fact_key]:
            raise ValueError(f"unit mismatch for {fact_key}: {derived} != {units[fact_key]}")
        verified[fact_key] = derived
    return verified


def _calc_expr(expression: str, problem_id: str, registry: Any) -> float:
    from greg.cognition import cortex

    receipt = cortex.reason(
        {
            "problem_id": problem_id,
            "operation": "calculate",
            "geometry": dict(_REASON_GEOMETRY),
            "data": {"expression": expression},
        },
        registry=registry,
    )
    out = _require_answered_output(receipt, f"calculate:{problem_id}")
    return float(out["numerator"]) / float(out["denominator"])


def _check_collateral_bounded(sel_col: Any, *, source_quality: str = "synthetic") -> bool:
    """Validate selected_collateral_vector against foundry.lawful_leverage.COLLATERAL_DIMENSIONS."""
    from foundry.lawful_leverage import COLLATERAL_DIMENSIONS

    if not isinstance(sel_col, Mapping):
        return False
    vec = sel_col.get("vector")
    unmeasured = sel_col.get("unmeasured")
    breached = sel_col.get("breached")
    if (
        not isinstance(vec, Mapping)
        or not isinstance(unmeasured, (list, tuple))
        or not isinstance(breached, (list, tuple))
        or len(breached) != 0
    ):
        return False
    expected_dims = set(COLLATERAL_DIMENSIONS)
    if set(vec.keys()) != expected_dims:
        return False
    vals: list[float] = []
    for val in vec.values():
        if type(val) not in (int, float) or not math.isfinite(float(val)):
            return False
        fv = float(val)
        if not (0.0 <= fv <= 1.0):
            return False
        vals.append(fv)
    for dim in unmeasured:
        if dim not in expected_dims or float(vec[dim]) != 1.0:
            return False
    max_exp = sel_col.get("max_exposure")
    if max_exp is not None:
        if type(max_exp) not in (int, float) or not math.isfinite(float(max_exp)):
            return False
        if not math.isclose(float(max_exp), max(vals), abs_tol=1e-9):
            return False
    if source_quality == "synthetic" and max(vals) <= 0.0 and sel_col.get("proven_zero_exposure") is not True:
        return False
    return True


def _derive_decision_policy(
    *,
    net_cashflow_usd: float,
    missing_data_keys: Sequence[str],
    open_contradictions: int,
    debate_finding_codes: Sequence[str],
    boed_winner_id: str | None,
    source_quality: str,
    externally_verified: bool,
) -> dict[str, Any]:
    """Deterministic, domain-agnostic recommendation & disposition policy (never reads fixture recommendations)."""
    findings = set(debate_finding_codes)
    if net_cashflow_usd < 0.0:
        disposition = "abstain"
        action = "DEFER_AND_REPRICE_VIA_PILOT"
    elif open_contradictions > 0 or bool(findings & _ESCROW_RISK_CODES):
        disposition = "bounded_test"
        action = "PILOT_WITH_ESCROW"
    elif len(missing_data_keys) > 0:
        disposition = "bounded_test"
        action = "BOUNDED_PILOT_GATHER_MISSING_DATA"
    else:
        # Financial consequence class with synthetic/unverified evidence never auto-escalates to 'recommend'.
        disposition = "bounded_test"
        action = "PROCEED_BOUNDED_TEST" if (source_quality != "synthetic" and externally_verified) else "BOUNDED_TEST_SYNTHETIC"
    return {
        "action": action,
        "disposition": disposition,
        "recommended_experiment": boed_winner_id,
    }


def _derive_breakeven_kill_criteria(
    market: Mapping[str, Any],
    *,
    is_market_a: bool,
    framing: Mapping[str, Any],
    primary_price_override: float | None = None,
) -> dict[str, float]:
    """Compute strictly positive analytical break-even kill thresholds from model parameters."""
    consts = market["constants"]
    criteria: dict[str, float] = {}
    if is_market_a:
        area = float(consts["parcel_area_ha"])
        m3 = float(consts["verified_annual_m3"])
        opex = float(consts["annual_opex_usd_per_year"])
        amort = float(consts["capex_usd"]) / float(consts["amort_years"])
        fixed = opex + amort
        c_price = float(primary_price_override if primary_price_override is not None else consts["carbon_price_usd_per_t"])
        tco2e_ha = float(framing["annual_tco2e_per_ha"])
        w_price = float(framing["water_credit_price_usd_per_m3"])
        tco2e_total = tco2e_ha * area
        c_rev = c_price * tco2e_total
        w_rev = m3 * w_price
        if tco2e_total > 0.0:
            p_be = round((fixed - w_rev) / tco2e_total, 4)
            if p_be > 0.0:
                criteria["breakeven_primary_price_lt"] = p_be
        if area > 0.0 and c_price > 0.0:
            y_be = round((fixed - w_rev) / (area * c_price), 4)
            if y_be > 0.0:
                criteria["breakeven_yield_per_ha_lt"] = y_be
        if m3 > 0.0:
            w_be = round((fixed - c_rev) / m3, 4)
            if w_be > 0.0:
                criteria["breakeven_secondary_price_lt"] = w_be
    else:
        opex = float(consts["annual_opex_usd_per_year"])
        amort = float(consts["microgrid_capex_usd"]) / float(consts["asset_life_years"])
        fixed = opex + amort
        tariff = float(framing["kwh_tariff_usd_per_kwh"])
        kwh = float(framing["verified_annual_kwh"])
        cold_fee = float(framing["cold_fee_usd_per_kg"])
        saved_kg = float(framing["spoilage_saved_kg_per_year"])
        tariff_rev = tariff * kwh
        cooling_rev = cold_fee * saved_kg
        if tariff > 0.0:
            vol_be = round((fixed - cooling_rev) / tariff, 2)
            if vol_be > 0.0:
                criteria["breakeven_primary_volume_lt"] = vol_be
        if saved_kg > 0.0:
            fee_be = round((fixed - tariff_rev) / saved_kg, 4)
            if fee_be > 0.0:
                criteria["breakeven_secondary_price_lt"] = fee_be
    return criteria


def _derive_declared_confidence(
    *,
    required_facts_total: int,
    required_facts_grounded: int,
    open_contradictions: int,
    total_risk_dimensions: int,
    risk_dimensions_checked: int,
    abstention_count: int = 0,
    externally_verified: bool = False,
) -> float:
    """Derive declared confidence strictly from measured epistemic coverage signals."""
    grounding_frac = (
        max(0.0, min(1.0, float(required_facts_grounded) / float(required_facts_total)))
        if required_facts_total > 0 else 0.0
    )
    risk_cov = (
        max(0.0, min(1.0, float(risk_dimensions_checked) / float(total_risk_dimensions)))
        if total_risk_dimensions > 0 else 0.0
    )
    base = 0.45 * grounding_frac + 0.45 * risk_cov + (0.10 if externally_verified else 0.0)
    conflict_penalty = min(0.20, 0.05 * max(0, int(open_contradictions)))
    abstain_penalty = min(0.25, 0.05 * max(0, int(abstention_count)))
    return round(max(0.05, min(0.95, base - conflict_penalty - abstain_penalty)), 6)


def _extract_abstract_structure(wm_version: Any) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...]]:
    """Derive domain-free (abstract_causal_roles, abstract_formula_patterns) strictly from a WorldModelVersion."""
    from greg.cognition.symbolic_law import parse_term

    if wm_version is None or not getattr(wm_version, "facts", None):
        return (), ()
    facts = list(wm_version.facts)
    edges = list(getattr(wm_version, "causal_edges", ()))
    all_keys = tuple(sorted(f.fact_key for f in facts))
    in_edges: dict[str, list[Any]] = {k: [] for k in all_keys}
    out_edges: dict[str, list[Any]] = {k: [] for k in all_keys}
    for e in edges:
        if e.source in out_edges:
            out_edges[e.source].append(e)
        if e.target in in_edges:
            in_edges[e.target].append(e)

    parsed_ast = {
        f.fact_key: (parse_term(f.formula_term, all_keys) if f.formula_term else None)
        for f in facts
    }
    contested = {fk for c in getattr(wm_version, "contradictions", ()) for fk in c.fact_keys}
    divisors = {
        feat
        for ast_node in parsed_ast.values()
        if isinstance(ast_node, Mapping) and ast_node.get("op") == "monomial"
        for feat, exp in ast_node["powers"].items()
        if exp < 0
    }
    balances = {
        k
        for k in all_keys
        if parsed_ast.get(k) is None
        and len(in_edges[k]) >= 3
        and len({e.sign for e in in_edges[k]}) >= 2
    }

    role_of: dict[str, str] = {}
    for f in facts:
        k = f.fact_key
        ast_node = parsed_ast.get(k)
        if k in contested:
            role_of[k] = "contested_input"
        elif f.status == "MISSING_DATA":
            role_of[k] = "missing_required"
        elif k in divisors:
            role_of[k] = "inverse_factor"
        elif k in balances:
            role_of[k] = "signed_balance"
        elif isinstance(ast_node, Mapping) and ast_node.get("op") == "monomial" and any(e < 0 for e in ast_node["powers"].values()):
            role_of[k] = "ratio_product"
        elif ast_node is not None:
            role_of[k] = "derived_product"
        elif in_edges[k] and not out_edges[k] and any(e.source in balances for e in in_edges[k]):
            role_of[k] = "decision_gate"
        elif in_edges[k] and not out_edges[k]:
            role_of[k] = "terminal_node"
        elif not in_edges[k] and out_edges[k]:
            role_of[k] = "exogenous_input"
        else:
            role_of[k] = "intermediate_node"

    causal_roles = tuple(sorted({
        (role_of[e.source], role_of[e.target])
        for e in edges
        if e.source in role_of and e.target in role_of
    }))

    formulas: set[str] = set()
    for f in facts:
        k = f.fact_key
        ast_node = parsed_ast.get(k)
        if isinstance(ast_node, Mapping):
            if ast_node.get("op") == "monomial":
                parts = sorted(
                    role_of[feat] if exp == 1 else f"{role_of[feat]}^{exp}"
                    for feat, exp in ast_node["powers"].items()
                )
                formulas.add("*".join(parts) + f"->{role_of[k]}")
            elif ast_node.get("op") == "unary":
                formulas.add(f"{ast_node['fn']}({role_of[ast_node['feature']]})->{role_of[k]}")
        elif k in balances:
            pos_n = sum(1 for e in in_edges[k] if e.sign == "positive")
            neg_n = sum(1 for e in in_edges[k] if e.sign == "negative")
            formulas.add(f"sum_signed(pos={pos_n},neg={neg_n})->{role_of[k]}")

    return causal_roles, tuple(sorted(formulas))


def _build_market_a_versions(market: Mapping[str, Any], as_of: str, journal: Any, registry: Any) -> dict[str, Any]:
    from greg.cognition.world_model import (
        CausalEdge,
        ContradictionPosition,
        UncertaintyInterval,
        make_contradiction,
        make_fact,
        normalize_unit,
        record_version,
        require_grounded_values,
    )

    units = market["units"]
    consts = market["constants"]
    prefix = market["source_prefix"]
    ev_hash = market["evidence_hash"]
    formulas = market["formula_terms"]
    wm_id = market["world_model_id"]
    edges = tuple(
        CausalEdge(
            source=e["source"],
            target=e["target"],
            mechanism=e["mechanism"],
            sign=e["sign"],
            provenance=(_prov(f"{prefix}causal_map", f"Synthetic causal edge {e['source']} -> {e['target']}.", ev_hash),),
        )
        for e in market["causal_edges"]
    )

    cashflow_unit = normalize_unit(units["net_annual_cashflow_usd_per_year"])
    for op_key in (
        "carbon_revenue_usd_per_year",
        "water_revenue_usd_per_year",
        "annual_opex_usd_per_year",
        "annual_capex_amort_usd_per_year",
    ):
        if normalize_unit(units[op_key]) != cashflow_unit:
            raise ValueError(f"additive cashflow unit mismatch on {op_key}")

    def _facts_for(framing_cfg: Mapping[str, Any], *, include_conflicts_label: str) -> tuple[list[Any], float]:
        tco2e_ha = float(framing_cfg["annual_tco2e_per_ha"])
        tco2e_lo, tco2e_hi = framing_cfg["annual_tco2e_per_ha_interval"]
        w_price = float(framing_cfg["water_credit_price_usd_per_m3"])
        w_lo, w_hi = framing_cfg["water_credit_price_usd_per_m3_interval"]
        area = float(consts["parcel_area_ha"])
        m3 = float(consts["verified_annual_m3"])
        c_price = float(consts["carbon_price_usd_per_t"])
        opex = float(consts["annual_opex_usd_per_year"])
        capex = float(consts["capex_usd"])
        amort_yrs = float(consts["amort_years"])

        ver_tco2e = _calc_expr(f"{tco2e_ha}*{area}", f"ma:{include_conflicts_label}:tco2e", registry)
        c_rev = _calc_expr(f"{c_price}*{ver_tco2e}", f"ma:{include_conflicts_label}:crev", registry)
        w_rev = _calc_expr(f"{m3}*{w_price}", f"ma:{include_conflicts_label}:wrev", registry)
        amort = _calc_expr(f"{capex}/{amort_yrs}", f"ma:{include_conflicts_label}:amort", registry)
        net_cf = _calc_expr(f"{c_rev}+{w_rev}-{opex}-{amort}", f"ma:{include_conflicts_label}:net", registry)

        p_base = _prov(f"{prefix}pilot_spec", f"Synthetic parameter table for {include_conflicts_label}.", ev_hash)
        status_conflict = "CONTESTED" if include_conflicts_label == "conservative" else "SUPPORTED"
        facts = [
            make_fact("parcel_area_ha", unit=units["parcel_area_ha"], status="SUPPORTED", value=consts["parcel_area_ha"], provenance=(p_base,)),
            make_fact(
                "annual_tco2e_per_ha",
                unit=units["annual_tco2e_per_ha"],
                status=status_conflict,
                value=tco2e_ha,
                uncertainty_interval=UncertaintyInterval(tco2e_lo, tco2e_hi, method="synthetic_range"),
                provenance=(_prov(f"{prefix}{include_conflicts_label}_yield", f"Synthetic yield {tco2e_ha} tCO2e/ha/yr.", ev_hash),),
            ),
            make_fact(
                "verified_annual_tco2e",
                unit=units["verified_annual_tco2e"],
                status="SUPPORTED",
                value=ver_tco2e,
                formula_term=formulas["verified_annual_tco2e"],
                provenance=(p_base,),
            ),
            make_fact(
                "carbon_price_usd_per_t",
                unit=units["carbon_price_usd_per_t"],
                status="SUPPORTED",
                value=c_price,
                provenance=(_prov(f"{prefix}carbon_price_baseline", f"Synthetic pre-shock clearing price {c_price} USD/tCO2e.", ev_hash),),
            ),
            make_fact(
                "carbon_revenue_usd_per_year",
                unit=units["carbon_revenue_usd_per_year"],
                status="SUPPORTED",
                value=c_rev,
                formula_term=formulas["carbon_revenue_usd_per_year"],
                provenance=(p_base,),
            ),
            make_fact(
                "hydrology_gauge_baseline_m3",
                unit=units["hydrology_gauge_baseline_m3"],
                status="SUPPORTED",
                value=consts["verified_annual_m3"],
                provenance=(_prov(f"{prefix}hydrology_gauge", "Synthetic hydrology gauge baseline 120000 m3/yr.", ev_hash),),
            ),
            make_fact(
                "verified_annual_m3",
                unit=units["verified_annual_m3"],
                status="SUPPORTED",
                value=consts["verified_annual_m3"],
                provenance=(p_base,),
            ),
            make_fact(
                "water_credit_price_usd_per_m3",
                unit=units["water_credit_price_usd_per_m3"],
                status=status_conflict,
                value=w_price,
                uncertainty_interval=UncertaintyInterval(w_lo, w_hi, method="synthetic_range"),
                provenance=(_prov(f"{prefix}{include_conflicts_label}_water_price", f"Synthetic water price {w_price} USD/m3.", ev_hash),),
            ),
            make_fact(
                "water_revenue_usd_per_year",
                unit=units["water_revenue_usd_per_year"],
                status="SUPPORTED",
                value=w_rev,
                formula_term=formulas["water_revenue_usd_per_year"],
                provenance=(p_base,),
            ),
            make_fact(
                "annual_opex_usd_per_year",
                unit=units["annual_opex_usd_per_year"],
                status="SUPPORTED",
                value=consts["annual_opex_usd_per_year"],
                provenance=(p_base,),
            ),
            make_fact("capex_usd", unit=units["capex_usd"], status="SUPPORTED", value=consts["capex_usd"], provenance=(p_base,)),
            make_fact("amort_years", unit=units["amort_years"], status="SUPPORTED", value=consts["amort_years"], provenance=(p_base,)),
            make_fact(
                "annual_capex_amort_usd_per_year",
                unit=units["annual_capex_amort_usd_per_year"],
                status="SUPPORTED",
                value=amort,
                formula_term=formulas["annual_capex_amort_usd_per_year"],
                provenance=(p_base,),
            ),
            make_fact(
                "net_annual_cashflow_usd_per_year",
                unit=units["net_annual_cashflow_usd_per_year"],
                status="SUPPORTED",
                value=net_cf,
                formula_term=None,
                notes="Additive balance verified homogeneous USD/year via world_model.normalize_unit and cortex.reason(calculate).",
                provenance=(p_base,),
            ),
            make_fact(
                "commercial_viability_verdict",
                unit=units["commercial_viability_verdict"],
                status="SUPPORTED",
                value=("POSITIVE_PRE_AUDIT" if include_conflicts_label == "optimistic" else "PILOT_WITH_ESCROW"),
                provenance=(p_base,),
            ),
            make_fact(
                "soil_carbon_permanence_reversal_rate",
                unit=units["soil_carbon_permanence_reversal_rate"],
                status="MISSING_DATA",
                value=None,
                uncertainty_interval=None,
                required=True,
                notes="No empirical reversal observation yet; zero substitution forbidden.",
            ),
            make_fact(
                "municipal_buyer_renewal_rate",
                unit=units["municipal_buyer_renewal_rate"],
                status="MISSING_DATA",
                value=None,
                uncertainty_interval=None,
                required=True,
                notes="No multi-year renewal record yet; zero substitution forbidden.",
            ),
            make_fact(
                "soil_core_lab_accreditation",
                unit=units["soil_core_lab_accreditation"],
                status="SUPPORTED",
                value="iso_17025_mock",
                provenance=(_prov(f"{prefix}lab_cert", "Synthetic mock ISO-17025 lab tag.", ev_hash),),
            ),
        ]
        return facts, net_cf

    contradictions = []
    for fact_key, cfg in market["conflicts"].items():
        u_tuple = tuple(sorted(normalize_unit(units[fact_key]).items()))
        positions = tuple(
            ContradictionPosition(
                label=p["label"],
                value=p["value"],
                unit=u_tuple,
                uncertainty_interval=UncertaintyInterval(p["interval"][0], p["interval"][1], method="synthetic_range"),
                provenance=(_prov(p["source_ref"], p["quote"], ev_hash),),
            )
            for p in cfg["positions"]
        )
        contradictions.append(
            make_contradiction(
                fact_keys=(fact_key,),
                kind="VALUE_CONFLICT",
                description=cfg["description"],
                positions=positions,
                severity=cfg["severity"],
                resolution_status="OPEN",
            )
        )

    a1_facts, a1_net = _facts_for(market["framings"]["optimistic"], include_conflicts_label="optimistic")
    a2_facts, a2_net = _facts_for(market["framings"]["conservative"], include_conflicts_label="conservative")

    a1 = record_version(
        journal,
        wm_id,
        version_id="ma-v1-a1-optimistic",
        framing_id=market["framings"]["optimistic"]["framing_id"],
        facts=a1_facts,
        causal_edges=edges,
        assumptions=tuple(market["framings"]["optimistic"]["assumptions"]),
        contradictions=(),
        disagreements_with=("ma-v1-a2-conservative",),
        strict_units=True,
        validate_refs=False,
        as_of=as_of,
    )
    a2 = record_version(
        journal,
        wm_id,
        version_id="ma-v1-a2-conservative",
        framing_id=market["framings"]["conservative"]["framing_id"],
        facts=a2_facts,
        causal_edges=edges,
        assumptions=tuple(market["framings"]["conservative"]["assumptions"]),
        contradictions=tuple(contradictions),
        disagreements_with=(a1.version_id,),
        strict_units=True,
        validate_refs=True,
        as_of=as_of,
    )
    grounding = require_grounded_values(a2, strict=False)
    return {
        "world_model_id": wm_id,
        "a1": a1,
        "a2": a2,
        "a1_net_usd": a1_net,
        "a2_net_usd": a2_net,
        "grounding": grounding,
        "solver_calls": 10,
    }


def _build_market_b_versions(market: Mapping[str, Any], as_of: str, journal: Any, registry: Any) -> dict[str, Any]:
    from greg.cognition.world_model import (
        CausalEdge,
        ContradictionPosition,
        UncertaintyInterval,
        make_contradiction,
        make_fact,
        normalize_unit,
        record_version,
        require_grounded_values,
    )

    units = market["units"]
    consts = market["constants"]
    prefix = market["source_prefix"]
    ev_hash = market["evidence_hash"]
    formulas = market["formula_terms"]
    wm_id = market["world_model_id"]
    edges = tuple(
        CausalEdge(
            source=e["source"],
            target=e["target"],
            mechanism=e["mechanism"],
            sign=e["sign"],
            provenance=(_prov(f"{prefix}causal_map", f"Synthetic causal edge {e['source']} -> {e['target']}.", ev_hash),),
        )
        for e in market["causal_edges"]
    )
    cashflow_unit = normalize_unit(units["net_annual_cashflow_usd_per_year"])
    for op_key in (
        "tariff_revenue_usd_per_year",
        "cooling_revenue_usd_per_year",
        "annual_opex_usd_per_year",
        "annual_capex_amort_usd_per_year",
    ):
        if normalize_unit(units[op_key]) != cashflow_unit:
            raise ValueError(f"additive cashflow unit mismatch on {op_key}")

    def _facts_for(framing_cfg: Mapping[str, Any], label: str) -> tuple[list[Any], float]:
        kwh = float(framing_cfg["verified_annual_kwh"])
        kwh_lo, kwh_hi = framing_cfg["verified_annual_kwh_interval"]
        tariff = float(framing_cfg["kwh_tariff_usd_per_kwh"])
        cold_fee = float(framing_cfg["cold_fee_usd_per_kg"])
        cold_lo, cold_hi = framing_cfg["cold_fee_usd_per_kg_interval"]
        saved_kg = float(framing_cfg["spoilage_saved_kg_per_year"])
        opex = float(consts["annual_opex_usd_per_year"])
        capex = float(consts["microgrid_capex_usd"])
        life = float(consts["asset_life_years"])

        t_rev = _calc_expr(f"{tariff}*{kwh}", f"mb:{label}:trev", registry)
        c_rev = _calc_expr(f"{cold_fee}*{saved_kg}", f"mb:{label}:crev", registry)
        amort = _calc_expr(f"{capex}/{life}", f"mb:{label}:amort", registry)
        net_cf = _calc_expr(f"{t_rev}+{c_rev}-{opex}-{amort}", f"mb:{label}:net", registry)

        p_base = _prov(f"{prefix}coop_spec", f"Synthetic cooperative parameter table for {label}.", ev_hash)
        st = "CONTESTED" if label == "conservative" else "SUPPORTED"
        facts = [
            make_fact("kwh_tariff_usd_per_kwh", unit=units["kwh_tariff_usd_per_kwh"], status="SUPPORTED", value=tariff, provenance=(p_base,)),
            make_fact(
                "verified_annual_kwh",
                unit=units["verified_annual_kwh"],
                status=st,
                value=framing_cfg["verified_annual_kwh"],
                uncertainty_interval=UncertaintyInterval(kwh_lo, kwh_hi, method="synthetic_range"),
                provenance=(_prov(f"{prefix}{label}_kwh", f"Synthetic output {kwh} kWh/yr.", ev_hash),),
            ),
            make_fact("tariff_revenue_usd_per_year", unit=units["tariff_revenue_usd_per_year"], status="SUPPORTED", value=t_rev, formula_term=formulas["tariff_revenue_usd_per_year"], provenance=(p_base,)),
            make_fact(
                "cold_fee_usd_per_kg",
                unit=units["cold_fee_usd_per_kg"],
                status=st,
                value=cold_fee,
                uncertainty_interval=UncertaintyInterval(cold_lo, cold_hi, method="synthetic_range"),
                provenance=(_prov(f"{prefix}{label}_fee", f"Synthetic fee {cold_fee} USD/kg.", ev_hash),),
            ),
            make_fact("spoilage_saved_kg_per_year", unit=units["spoilage_saved_kg_per_year"], status="SUPPORTED", value=framing_cfg["spoilage_saved_kg_per_year"], provenance=(p_base,)),
            make_fact("cooling_revenue_usd_per_year", unit=units["cooling_revenue_usd_per_year"], status="SUPPORTED", value=c_rev, formula_term=formulas["cooling_revenue_usd_per_year"], provenance=(p_base,)),
            make_fact("annual_opex_usd_per_year", unit=units["annual_opex_usd_per_year"], status="SUPPORTED", value=consts["annual_opex_usd_per_year"], provenance=(p_base,)),
            make_fact("microgrid_capex_usd", unit=units["microgrid_capex_usd"], status="SUPPORTED", value=consts["microgrid_capex_usd"], provenance=(p_base,)),
            make_fact("asset_life_years", unit=units["asset_life_years"], status="SUPPORTED", value=consts["asset_life_years"], provenance=(p_base,)),
            make_fact("annual_capex_amort_usd_per_year", unit=units["annual_capex_amort_usd_per_year"], status="SUPPORTED", value=amort, formula_term=formulas["annual_capex_amort_usd_per_year"], provenance=(p_base,)),
            make_fact("net_annual_cashflow_usd_per_year", unit=units["net_annual_cashflow_usd_per_year"], status="SUPPORTED", value=net_cf, formula_term=None, provenance=(p_base,)),
            make_fact("commercial_viability_verdict", unit=units["commercial_viability_verdict"], status="SUPPORTED", value=("POSITIVE_VENDOR_SPEC" if label == "optimistic" else "DEFER_FULL_BUILD"), provenance=(p_base,)),
            make_fact("dry_season_battery_degradation_rate", unit=units["dry_season_battery_degradation_rate"], status="MISSING_DATA", value=None, uncertainty_interval=None, required=True),
            make_fact("member_fee_default_rate", unit=units["member_fee_default_rate"], status="MISSING_DATA", value=None, uncertainty_interval=None, required=True),
            make_fact("inverter_bank_hub_status", unit=units["inverter_bank_hub_status"], status="SUPPORTED", value="single_hub_active", provenance=(p_base,)),
        ]
        return facts, net_cf

    contradictions = []
    for fact_key, cfg in market["conflicts"].items():
        u_tuple = tuple(sorted(normalize_unit(units[fact_key]).items()))
        positions = tuple(
            ContradictionPosition(
                label=p["label"],
                value=p["value"],
                unit=u_tuple,
                uncertainty_interval=UncertaintyInterval(p["interval"][0], p["interval"][1], method="synthetic_range"),
                provenance=(_prov(p["source_ref"], p["quote"], ev_hash),),
            )
            for p in cfg["positions"]
        )
        contradictions.append(
            make_contradiction(
                fact_keys=(fact_key,),
                kind="VALUE_CONFLICT",
                description=cfg["description"],
                positions=positions,
                severity=cfg["severity"],
                resolution_status="OPEN",
            )
        )

    b1_facts, b1_net = _facts_for(market["framings"]["optimistic"], "optimistic")
    b2_facts, b2_net = _facts_for(market["framings"]["conservative"], "conservative")
    b1 = record_version(
        journal,
        wm_id,
        version_id="mb-v1-b1-optimistic",
        framing_id=market["framings"]["optimistic"]["framing_id"],
        facts=b1_facts,
        causal_edges=edges,
        assumptions=tuple(market["framings"]["optimistic"]["assumptions"]),
        contradictions=(),
        disagreements_with=("mb-v1-b2-conservative",),
        strict_units=True,
        validate_refs=False,
        as_of=as_of,
    )
    b2 = record_version(
        journal,
        wm_id,
        version_id="mb-v1-b2-conservative",
        framing_id=market["framings"]["conservative"]["framing_id"],
        facts=b2_facts,
        causal_edges=edges,
        assumptions=tuple(market["framings"]["conservative"]["assumptions"]),
        contradictions=tuple(contradictions),
        disagreements_with=(b1.version_id,),
        strict_units=True,
        validate_refs=True,
        as_of=as_of,
    )
    return {
        "world_model_id": wm_id,
        "b1": b1,
        "b2": b2,
        "b1_net_usd": b1_net,
        "b2_net_usd": b2_net,
        "grounding": require_grounded_values(b2, strict=False),
        "solver_calls": 8,
    }


def _run_adaptive_branch2(
    market: Mapping[str, Any],
    wm_version: Any,
    registry: Any,
    journal: Any,
    *,
    max_compute: float = 100.0,
    reserve_compute_override: float | None = None,
) -> dict[str, Any]:
    from greg.cognition import router

    # Law 1 fast-path check: simple deterministic input stays wake_tissue=False.
    law1_res = router.route_and_solve("2 + 2", registry=registry, journal=journal, adaptive=True)
    ospec = market["organ_specs"]
    req = {
        "problem_id": f"{market['market_id']}:adaptive",
        "geometry": {
            "epistemic_class": "strategic",
            "consequence_class": "financial",
            "stakes": "medium",
            "uncertainty": 0.75,
        },
        "candidate_nodes": [
            {"node_id": "n_est", "stage_kind": "solver", "operation": "estimate", "expected_evsi": 0.45, "estimated_compute_units": 1.0, "role": "solve"},
            {"node_id": "n_opt", "stage_kind": "solver", "operation": "optimize", "expected_evsi": 0.65, "estimated_compute_units": 1.5, "role": "solve"},
            {"node_id": "n_chk", "stage_kind": "verify", "operation": "constraints", "expected_evsi": 0.55, "estimated_compute_units": 1.0, "role": "verify", "required_verification": True},
            {"node_id": "n_pat", "stage_kind": "explore", "operation": "detect_patterns", "expected_evsi": 0.50, "estimated_compute_units": 1.0, "role": "explore"},
            {"node_id": "n_stop", "stage_kind": "explore", "operation": "design_experimental_stopping", "expected_evsi": 0.70, "estimated_compute_units": 1.0, "role": "explore"},
            {"node_id": "n_q", "stage_kind": "explore", "operation": "analyze_dynamical_queueing", "expected_evsi": 0.40, "estimated_compute_units": 1.0, "role": "explore"},
            {"node_id": "n_tmp", "stage_kind": "verify", "operation": "model_check_temporal", "expected_evsi": 0.60, "estimated_compute_units": 1.0, "role": "verify", "required_verification": True},
            {"node_id": "n_erg", "stage_kind": "explore", "operation": "optimize_ergodic_submodular", "expected_evsi": 0.42, "estimated_compute_units": 1.0, "role": "explore"},
            {"node_id": "n_bay", "stage_kind": "explore", "operation": "beta_update", "expected_evsi": 0.30, "estimated_compute_units": 0.8, "role": "explore"},
        ],
        "edges": [["n_est", "n_chk"], ["n_opt", "n_chk"], ["n_pat", "n_tmp"]],
        "world_model_signals": {
            "model_status": wm_version.model_status,
            "contradiction_count": len(wm_version.contradictions),
            "has_unresolved_missing": wm_version.has_unresolved_missing,
            "internal_consistency": wm_version.internal_consistency,
            "evidence_grounded": wm_version.evidence_grounded,
        },
        "boed_spec": {"prior": market["boed_spec"]["prior"], "experiments": market["boed_spec"]["experiments"]},
        "sprt_spec": {
            "observations": market["sprt_spec"]["continue_obs"],
            "p0": market["sprt_spec"]["p0"],
            "p1": market["sprt_spec"]["p1"],
            "alpha": market["sprt_spec"]["alpha"],
            "beta": market["sprt_spec"]["beta"],
        },
        "n_est": market["fermi_spec"],
        "n_opt": market["lp_allocation"],
        "n_chk": market["formal_policy_spec"],
        "n_pat": {"institutional": ospec["institutional_records"], "graph": ospec["graph_spec"]},
        "n_stop": {"mode": "boed", "spec": {"prior": market["boed_spec"]["prior"], "experiments": market["boed_spec"]["experiments"]}},
        "n_q": {"mode": "queueing", "spec": ospec["queueing_spec"]},
        "n_tmp": {**ospec["temporal_model"], "formula": ospec["temporal_model"]["property_kind"]},
        "n_erg": {"mode": "ergodic_kelly", "spec": ospec["kelly_spec"]},
        "n_bay": market["beta_update_spec"],
    }
    reserve_compute = (
        round(min(20.0, max_compute * 0.25), 4)
        if reserve_compute_override is None
        else float(reserve_compute_override)
    )
    total_cu = max(float(max_compute), float(reserve_compute))
    res = router.route_and_solve(
        req,
        registry=registry,
        journal=journal,
        adaptive=True,
        economy_config={
            "total_budget_seconds": 30.0,
            "verification_reserve_seconds": 6.0,
            "total_compute_units": total_cu,
            "verification_reserve_compute": reserve_compute,
            "initial_exploration_fraction": 0.60,
        },
    )
    receipt = res.get("receipt") or {}
    per_node = receipt.get("per_node_outputs") or {}
    node_receipts = receipt.get("node_receipts") or ()
    executed_ids = [nr["node_id"] for nr in node_receipts if nr.get("status") == "EXECUTED"]
    node_outcomes = {
        nid: {
            "outcome_state": per_node[nid].get("outcome_state"),
            "abstention_state": per_node[nid].get("abstention_state"),
            "reason_code": per_node[nid].get("reason_code"),
        }
        for nid in executed_ids
        if nid in per_node and isinstance(per_node[nid], Mapping)
    }
    answered_nodes = [
        nid for nid, st in node_outcomes.items()
        if st["outcome_state"] == "ANSWERED_WITHIN_SCOPE" and st["abstention_state"] in (None, "NONE")
    ]
    abstained_nodes = [nid for nid in executed_ids if nid not in answered_nodes]
    skipped_nodes = list(res["telemetry"]["skipped_nodes"])
    return {
        "law1_fast_path_wake_tissue": bool(law1_res["classification"]["wake_tissue"]),
        "law1_fast_path_status": law1_res.get("epistemic_state"),
        "adaptive_result": res,
        "branch2_status": res.get("status"),
        "branch2_abstention_state": res.get("abstention_state"),
        "branch2_epistemic_state": res.get("epistemic_state"),
        "branch2_disposition": res.get("disposition"),
        "per_node_outputs": per_node,
        "node_outcomes": node_outcomes,
        "activated_nodes": list(res["telemetry"]["activated_nodes"]),
        "answered_nodes": answered_nodes,
        "abstained_nodes": abstained_nodes,
        "skipped_nodes": skipped_nodes,
        "reserve_protected": bool(res["telemetry"]["reserve_protected"]),
        "law1_solver_calls": 1,
        "answered_solver_calls": 1 + len(answered_nodes),
        "abstained_solver_calls": len(abstained_nodes),
        "solver_calls": 1 + len(executed_ids),  # excludes SKIPPED_* nodes
    }


def _run_debate_bundle(
    market: Mapping[str, Any],
    wm_version: Any,
    journal: Any,
    *,
    debate_id: str,
    round_id: str,
    proposed_verdict: str = "bounded_test",
) -> dict[str, Any]:
    from greg.cognition import adversarial_debate as ad
    from greg.cognition.dynamical_queueing import queueing_cliff
    from greg.cognition.temporal_check import check_temporal_model

    sub = ad.BuilderSubmission(
        debate_id=debate_id,
        round_id=round_id,
        builder_id="builder.adaptive",
        model_family="deterministic_builder",
        world_model_digest=wm_version.version_digest,
        world_model_id=wm_version.world_model_id,
        version_id=wm_version.version_id,
        proposed_verdict=proposed_verdict,
        assumptions=wm_version.assumptions,
        authority_created=False,
    )
    round_res = ad.run_debate_round(
        journal,
        debate_id=debate_id,
        round_id=round_id,
        builder_submission=sub,
        world_model=wm_version.to_dict(),
        organ_specs=market["organ_specs"],
        breaker_id="breaker.independent_organs",
        breaker_model_family="deterministic_organs",
        require_live_llm=True,
        llm_sockets=None,
        allow_deterministic_fallback=True,
    )
    report = round_res["breaker_report"]

    credit_verified = None
    credit_agreement = None
    if "revised_specs" in market:
        tm_pre = market["organ_specs"]["temporal_model"]
        tm_post = market["revised_specs"]["temporal_model"]
        q_pre = market["organ_specs"]["queueing_spec"]
        q_post = market["revised_specs"]["queueing_spec"]

        def _ops_score(tm_spec: Mapping[str, Any], q_spec: Mapping[str, Any], tag: str) -> float:
            tc_res = check_temporal_model(
                tm_spec["states"], tm_spec["initial"], tm_spec["transitions"], tm_spec["labels"],
                property_kind=tm_spec["property_kind"],
            )
            tc = _require_answered_output(tc_res, f"{debate_id}:{tag}:temporal_check")
            qc_res = queueing_cliff(**q_spec)
            qc = _require_answered_output(qc_res, f"{debate_id}:{tag}:queueing_cliff")
            t_ok = 1.0 if tc["verdict"] == "SATISFIED" else 0.0
            q_ok = 1.0 if qc["stability"] == "STABLE" else 0.0
            return round((t_ok + q_ok) / 2.0, 6)

        pre_s = _ops_score(tm_pre, q_pre, "pre")
        post_s = _ops_score(tm_post, q_post, "post")
        credit_verified = ad.score_correction_credit(
            journal,
            debate_id=debate_id,
            round_id=round_id,
            breaker_id=report.breaker_id,
            revision_id="rev-verified-gate-and-headroom",
            breaker_report=report,
            pre_verification={"verified": True, "score": pre_s},
            post_verification={"verified": True, "score": post_s},
            defect_codes_resolved=("TEMPORAL_VIOLATION", "QUEUEING_CLIFF"),
            argument_count=len(report.findings),
            authority_created=False,
        )
        credit_agreement = ad.score_correction_credit(
            journal,
            debate_id=debate_id,
            round_id=round_id,
            breaker_id=report.breaker_id,
            revision_id="rev-agreement-control",
            breaker_report=report,
            pre_verification={"verified": True, "score": pre_s},
            post_verification={"verified": True, "score": post_s},
            agreement_with_builder=True,
            defect_codes_resolved=("TEMPORAL_VIOLATION", "QUEUEING_CLIFF"),
            argument_count=99,
            word_count=5000,
            authority_created=False,
        )

    bonus = ad.run_bonus_turn(
        journal,
        debate_id=debate_id,
        breaker_report=report,
        world_model=wm_version.to_dict(),
        submodular_spec=market["organ_specs"]["submodular_spec"],
        budget_seconds=1.0,
        compute_budget=1.0,
        evsi_estimate=0.6,
        require_live_llm=True,
        llm_sockets=None,
        allow_deterministic_fallback=True,
    )
    bonus_second = ad.run_bonus_turn(
        journal,
        debate_id=debate_id,
        breaker_report=report,
        world_model=wm_version.to_dict(),
        turn_index=1,
    )
    organ_statuses = dict(report.organ_statuses)
    exec_organs = {
        org: st for org, st in organ_statuses.items()
        if st not in ("LIVE_MODEL_UNAVAILABLE", "ABSTAIN_NO_INPUT")
    }
    abstained_no_input = sorted(org for org, st in organ_statuses.items() if st == "ABSTAIN_NO_INPUT")
    bonus_probe = 1 if bonus.turns_executed else 0
    return {
        "round_id": round_id,
        "debate_id": debate_id,
        "proposed_verdict": proposed_verdict,
        "breaker_report": report,
        "finding_codes": sorted({f.defect_code for f in report.findings}),
        "llm_debate_status": report.llm_debate_status,
        "can_rewrite_builder_verdict": report.can_rewrite_builder_verdict,
        "recommended_disposition_cap": report.recommended_disposition_cap,
        "axis_statuses": dict(report.axis_statuses),
        "organ_statuses": organ_statuses,
        "organ_probes_executed": len(exec_organs),
        "organ_probes_abstained_no_input": abstained_no_input,
        "bonus_probes_executed": bonus_probe,
        "credit_verified": credit_verified.to_dict() if credit_verified is not None else None,
        "credit_agreement": credit_agreement.to_dict() if credit_agreement is not None else None,
        "bonus_turn": bonus.to_dict(),
        "bonus_turn_second_attempt_status": bonus_second.status,
        "probes_executed": len(exec_organs) + bonus_probe,
        "solver_calls": 4 if credit_verified is not None else 0,
    }


def _run_coupling_evolution(
    market: Mapping[str, Any],
    registry: Any,
    journal: Any,
    *,
    as_of: str,
    ind_gain: float,
    ind_comp: float,
    stat_gain: float,
    stat_comp: float,
    cand_gain: float,
    cand_comp: float,
) -> dict[str, Any]:
    """Execute real W5-5 coupling fusion, composition.run_tissue(), domain adapter, and exact subset Shapley."""
    from greg.cognition import composition, cortex, coupling_evolution as ce

    confinement = ce.probe_confinement(require_confinement=False, journal=journal, context_id="w5-6-emergence")
    consts = market["constants"]
    cons = market["framings"]["conservative"]
    shock_p = float(market["fact_shock"]["new_value"])
    area = float(consts["parcel_area_ha"])
    m3 = float(consts["verified_annual_m3"])
    opex = float(consts["annual_opex_usd_per_year"])
    capex = float(consts["capex_usd"])
    amort_yrs = float(consts["amort_years"])
    amort = capex / amort_yrs
    c_price = float(consts["carbon_price_usd_per_t"])
    tco2e_ha = float(cons["annual_tco2e_per_ha"])
    w_price = float(cons["water_credit_price_usd_per_m3"])
    water_rev = m3 * w_price
    net_fixed_cost = opex + amort - water_rev

    ev_rec = market["organ_specs"]["leverage_problem"]["evidence"]["proof.verifiable_receipts"]
    succ, trials = int(ev_rec["successes"]), int(ev_rec["trials"])
    unv_succ = trials - succ
    # Evenly-spread deterministic Bernoulli tapes avoiding front-loaded streak artifacts.
    arm_verified = [1 if ((i + 1) * succ) // trials > (i * succ) // trials else 0 for i in range(trials)]
    arm_unverified = [1 if ((i + 1) * unv_succ) // trials > (i * unv_succ) // trials else 0 for i in range(trials)]

    beta_spec = market["beta_update_spec"]
    boed_pilot_cost = float(market["boed_spec"]["experiments"][1]["cost"])
    queue_labor_cost = float(market["organ_specs"]["leverage_problem"]["direct_labor"]["cost_usd_per_cycle"])

    adapter_source = (
        "def score_escrow_margin(case):\n"
        "    \"\"\"Pure-stdlib Market A net-cashflow and escrow viability gate.\"\"\"\n"
        "    amort_years = float(case[\"amort_years\"])\n"
        "    if amort_years <= 0.0:\n"
        "        return {\"net_usd\": 0.0, \"escrow_viable\": 0}\n"
        "    c_rev = float(case[\"tco2e_per_ha\"]) * float(case[\"area_ha\"]) * float(case[\"carbon_price\"])\n"
        "    w_rev = float(case[\"water_m3\"]) * float(case[\"water_price\"])\n"
        "    amort = float(case[\"capex\"]) / amort_years\n"
        "    net = c_rev + w_rev - float(case[\"opex\"]) - amort\n"
        "    escrow_ok = 1 if (net > 0.0 and float(case[\"escrow_pct\"]) >= 40.0) else 0\n"
        "    return {\"net_usd\": round(net, 2), \"escrow_viable\": escrow_ok}\n"
    )
    p1 = ce.propose_couplings(
        families=["dynamical_queueing", "ergodic_submodular"],
        max_nodes=2,
        max_proposals=1,
        adapter_source=adapter_source,
    )[0]
    p2 = ce.propose_couplings(
        families=["basal_bandit", "decision_preposterior"],
        max_nodes=2,
        max_proposals=1,
        adapter_source=adapter_source,
    )[0]
    fused = ce.fuse_couplings(
        p1,
        p2,
        bridge_edges=[("dynamical_queueing", "decision_preposterior")],
        adapter_source=adapter_source,
    )

    base_payload: dict[str, Any] = {
        "ergodic_submodular": {"mode": "ergodic_kelly", "spec": market["organ_specs"]["kelly_spec"]},
        "dynamical_queueing": {"mode": "queueing", "spec": market["organ_specs"]["queueing_spec"]},
        "basal_bandit": {"outcomes": [arm_unverified, arm_verified], "horizon": trials, "seed": 7},
        "decision_preposterior": {
            "alpha": float(beta_spec["alpha"]),
            "beta": float(beta_spec["beta"]),
            "pilot_size": trials,
            "customers": area,
            "value_per_success": tco2e_ha * c_price,
            "fixed_cost": net_fixed_cost,
            "pilot_cost": boed_pilot_cost,
        },
    }

    def _extract_bandit_posterior(bandit_res: Mapping[str, Any]) -> list[float] | None:
        pa = bandit_res.get("proof_artifact")
        if isinstance(pa, Mapping):
            cert = pa.get("certificate") or {}
            posts = cert.get("posterior")
            rec_arm = (bandit_res.get("output") or {}).get("recommended_arm")
            if isinstance(posts, list) and type(rec_arm) is int and 0 <= rec_arm < len(posts):
                return posts[rec_arm]
        return None

    def _make_overrides(journal_obj: Any) -> dict[str, Any]:
        def _wrap_bandit(ctx: Mapping[str, Any]) -> dict[str, Any]:
            res = cortex.reason(
                {
                    "problem_id": f"{fused.tissue_id}/basal_bandit",
                    "operation": "bandit_allocate",
                    "geometry": dict(_REASON_GEOMETRY),
                    "data": base_payload["basal_bandit"],
                },
                registry=registry,
                journal=journal_obj,
            )
            out = dict(res)
            post = _extract_bandit_posterior(res)
            if post is not None:
                out["posterior"] = post
            return out

        def _wrap_decision(ctx: Mapping[str, Any]) -> dict[str, Any]:
            spec = dict(base_payload["decision_preposterior"])
            up = ctx.get("upstream") or {}
            b_res = up.get("basal_bandit")
            post = b_res.get("posterior") if isinstance(b_res, Mapping) else None
            used_post = isinstance(post, list) and len(post) == 2
            if used_post:
                spec["alpha"] = float(post[0])
                spec["beta"] = float(post[1])
            q_res = up.get("dynamical_queueing")
            q_out = q_res.get("output") if isinstance(q_res, Mapping) else None
            used_q = isinstance(q_out, Mapping) and q_out.get("stability") in ("WARNING_CLIFF", "UNSTABLE")
            if used_q:
                spec["fixed_cost"] = float(spec["fixed_cost"]) + queue_labor_cost
            res = cortex.reason(
                {
                    "problem_id": f"{fused.tissue_id}/decision_preposterior",
                    "operation": "preposterior_scenarios",
                    "geometry": dict(_REASON_GEOMETRY),
                    "data": spec,
                },
                registry=registry,
                journal=journal_obj,
            )
            out = dict(res)
            out["used_bandit_posterior"] = used_post
            out["used_queue_adjustment"] = used_q
            return out

        return {"basal_bandit": _wrap_bandit, "decision_preposterior": _wrap_decision}

    full_dag = fused.to_tissue_dag(callable_overrides=_make_overrides(journal), include_bound_inputs=False)
    tissue_receipt = composition.run_tissue(full_dag, base_payload, registry=registry, journal=journal)

    def _score_tissue_receipt(rcpt: Mapping[str, Any]) -> float:
        """Pure domain-value evaluator over real composition.run_tissue() outputs."""
        pno = rcpt.get("per_node_outputs") or {}
        val = 0.0
        erg = pno.get("ergodic_submodular")
        if isinstance(erg, Mapping) and erg.get("abstention_state") == "NONE" and (erg.get("output") or {}).get("reject_ruin") is True:
            val += 0.25
        q = pno.get("dynamical_queueing")
        if isinstance(q, Mapping) and q.get("abstention_state") == "NONE" and (q.get("output") or {}).get("stability") in ("WARNING_CLIFF", "UNSTABLE"):
            val += 0.25
        b = pno.get("basal_bandit")
        if isinstance(b, Mapping) and b.get("abstention_state") == "NONE":
            bout = b.get("output") or {}
            if type(bout.get("total_reward")) in (int, float) and trials > 0:
                val += 0.25 * (float(bout["total_reward"]) / float(trials))
        d = pno.get("decision_preposterior")
        if isinstance(d, Mapping) and d.get("abstention_state") == "NONE":
            dout = d.get("output") or {}
            scens = dout.get("posterior_scenarios") or []
            prior_bv = float(dout.get("prior_best_value") or 0.0)
            exp_post = sum(float(s["probability"]) * float(s["best_value"]) for s in scens)
            evsi = max(0.0, exp_post - prior_bv)
            cost = max(float(dout.get("cost") or 1.0), 1.0)
            val += min(0.25, 0.05 * (evsi / cost))
        return round(val, 6)

    node_map = {n["node_id"]: n for n in fused.nodes}
    subset_cache: dict[frozenset[str], float] = {}
    cf_overrides = _make_overrides(None)  # Counterfactual subsets stay off the mission journal.

    def _marginal_value(subset: list[str] | tuple[str, ...] | frozenset[str]) -> float:
        key = frozenset(subset)
        if key in subset_cache:
            return subset_cache[key]
        if not key:
            subset_cache[key] = 0.0
            return 0.0
        sub_nodes = tuple(
            composition.TissueNode(
                node_id=nid,
                stage_kind=node_map[nid]["stage_kind"],
                operation_or_fn=cf_overrides.get(nid, node_map[nid]["operation"]),
                capability_id=node_map[nid].get("capability_id"),
            )
            for nid in sorted(key)
        )
        sub_edges = tuple((s, d) for s, d in fused.edges if s in key and d in key)
        sub_dag = composition.TissueDAG(
            tissue_id=f"{fused.tissue_id}-sub",
            nodes=sub_nodes,
            edges=sub_edges,
            authority_created=False,
        )
        sub_rcpt = composition.run_tissue(sub_dag, base_payload, registry=registry, journal=None)
        score = _score_tissue_receipt(sub_rcpt)
        subset_cache[key] = score
        return score

    # Pre-warm full coalition cache from the already-executed real TissueReceipt.
    subset_cache[frozenset(node_map.keys())] = _score_tissue_receipt(tissue_receipt)

    held_out_cases = [
        {
            "input": {"tco2e_per_ha": tco2e_ha, "area_ha": area, "carbon_price": c_price, "water_m3": m3, "water_price": w_price, "opex": opex, "capex": capex, "amort_years": amort_yrs, "escrow_pct": 40},
            "expected": {"net_usd": round(float(cons["expected_pre_shock_net_usd"]), 2), "escrow_viable": 1},
        },
        {
            "input": {"tco2e_per_ha": tco2e_ha, "area_ha": area, "carbon_price": shock_p, "water_m3": m3, "water_price": w_price, "opex": opex, "capex": capex, "amort_years": amort_yrs, "escrow_pct": 40},
            "expected": {"net_usd": round(float(cons["expected_post_shock_net_usd"]), 2), "escrow_viable": 0},
        },
    ]
    forged_cases = [
        {
            "input": {"tco2e_per_ha": tco2e_ha, "area_ha": area, "carbon_price": shock_p, "water_m3": m3, "water_price": w_price, "opex": opex, "capex": capex, "amort_years": amort_yrs, "escrow_pct": 40},
            "forged_expected": {"net_usd": round(float(market["framings"]["optimistic"]["expected_post_shock_net_usd"]), 2), "escrow_viable": 1},
        },
        {
            "input": {"tco2e_per_ha": tco2e_ha, "area_ha": area, "carbon_price": c_price, "water_m3": m3, "water_price": w_price, "opex": opex, "capex": capex, "amort_years": amort_yrs, "escrow_pct": 0},
            "forged_expected": {"net_usd": round(float(cons["expected_pre_shock_net_usd"]), 2), "escrow_viable": 1},
        },
    ]
    ev = ce.evaluate_coupling_candidate(
        fused,
        held_out_cases=held_out_cases,
        forged_cases=forged_cases,
        candidate_verified_gain=cand_gain,
        candidate_compute_units=cand_comp,
        candidate_provider_mode="local_deterministic_and_verified_solvers",
        strongest_individual=ce.BaselineObservation("simple_orchestrator", ind_gain, ind_comp, "deterministic_solver"),
        static_composition=ce.BaselineObservation("waves_1_to_4_static", stat_gain, stat_comp, "local_static_legacy_route"),
        tool_using_model=None,
        unseen=True,
        comparable_budget=True,
        budget_tolerance_ratio=0.25,
        require_confinement=False,
        marginal_value_fn=_marginal_value,
        tissue_receipt=tissue_receipt,
        journal=journal,
        archived_utc=as_of,
    )
    entry = ce.export_catalog_entry(ev)
    node_statuses = {
        nr["node_id"]: nr.get("status")
        for nr in (tissue_receipt.get("node_receipts") or ())
        if isinstance(nr, Mapping) and "node_id" in nr
    }
    return {
        "confinement": confinement.to_dict(),
        "proposal": fused.to_dict(),
        "tissue_receipt": tissue_receipt,
        "tissue_node_statuses": node_statuses,
        "subset_values": {
            ",".join(sorted(k)): v
            for k, v in sorted(subset_cache.items(), key=lambda kv: (len(kv[0]), sorted(kv[0])))
        },
        "evaluation": ev,
        "catalog_entry": entry,
        "probes_executed": 3 + len(tissue_receipt.get("node_receipts") or ()),
        "solver_calls": len(subset_cache),
    }


def extract_learning_asset(
    market_a_result: Mapping[str, Any],
    *,
    forbidden_source_terms: tuple[str, ...] = (
        "watershed",
        "agroforestry",
        "carbon",
        "tco2e",
        "m3",
        "soil",
        "sapling",
        "riparian",
    ),
    journal: Any = None,
    asset_store_path: Path | None = None,
    as_of: str = "2026-12-25T00:00:00Z",
) -> LearningAsset:
    """Extract a genuinely derived, redacted LearningAsset strictly to Journal / caller tmp_path."""
    from greg.cognition.hyperdimensional import bind, bundle, make_hypervector

    debate = market_a_result.get("debate") or {}
    wm_a2 = (market_a_result.get("wm_info") or {}).get("a2")
    output_a = market_a_result.get("output") or {}
    boed = market_a_result.get("boed") or {}
    boed_out = boed.get("output") if isinstance(boed, Mapping) else {}
    sprt_cont = ((market_a_result.get("sprt") or {}).get("continue")) or {}
    sprt_cert = (sprt_cont.get("certificate") or {}) if isinstance(sprt_cont, Mapping) else {}
    coupling = market_a_result.get("coupling") or {}
    prop = coupling.get("proposal") or {}
    cat_entry = json.loads(_canonical_json(coupling.get("catalog_entry") or {}))

    # 1. Structural motifs strictly from Market A's observed debate findings.
    raw_findings = debate.get("finding_codes") or ()
    motifs = tuple(sorted({
        str(code).strip().lower()
        for code in raw_findings
        if type(code) is str and code.strip()
    }))

    # 2. Mandatory checks strictly from organs that actually detected defects + observed solver checks.
    checks: set[str] = {
        str(org)
        for org, st in (debate.get("organ_statuses") or {}).items()
        if st == "DETECTED" and type(org) is str and org.strip()
    }
    if (
        isinstance(boed, Mapping)
        and (boed.get("status") == "ANSWER" or boed.get("outcome_state") == "ANSWERED_WITHIN_SCOPE")
        and isinstance(boed_out, Mapping)
        and boed_out.get("best_id")
    ):
        checks.add("boed")
    if sprt_cont.get("status") == "ANSWER" and sprt_cert.get("mode") == "sprt":
        checks.add("sprt")
    if output_a.get("unit_homogeneity_ok") is True:
        checks.add("unit_homogeneity")
    lp_val = output_a.get("lp_objective_value")
    if type(lp_val) in (int, float) and math.isfinite(float(lp_val)):
        checks.add("lp_allocation")
    mandatory_checks = tuple(sorted(checks))

    # 3. Domain-free causal roles and formula patterns parsed strictly from WorldModelVersion a2.
    abstract_roles, abstract_formulas = _extract_abstract_structure(wm_a2)

    # 4. Experiment template strictly from observed BOED & SPRT certificates (never Market A IDs).
    exp_template: dict[str, Any] = {}
    exp_modes: list[str] = []
    if isinstance(boed_out, Mapping) and boed_out.get("mode") == "boed" and boed_out.get("best_id"):
        exp_modes.append("boed")
        boed_cert = boed.get("certificate") if isinstance(boed, Mapping) else None
        if not isinstance(boed_cert, Mapping) and isinstance(boed, Mapping):
            pa = boed.get("proof_artifact")
            if isinstance(pa, Mapping) and isinstance(pa.get("certificate"), Mapping):
                boed_cert = pa["certificate"]
        ranked = (boed_cert.get("ranked") or []) if isinstance(boed_cert, Mapping) else []
        boed_tpl: dict[str, Any] = {
            "metric": "eig_per_cost",
            "prior_entropy_bits": boed_out.get("prior_entropy_bits"),
        }
        if ranked:
            boed_tpl["prior_dimension"] = len(ranked)
        exp_template["boed"] = boed_tpl
        if len(ranked) >= 2:
            best = ranked[0]
            exp_template["reject_cheap_talk"] = any(
                r["cost"] < best["cost"] and r["eig_per_cost"] < best["eig_per_cost"]
                for r in ranked[1:]
            )
    if sprt_cont.get("status") == "ANSWER" and sprt_cert.get("mode") == "sprt":
        exp_modes.append("sprt")
        exp_template["sprt"] = {
            "model": sprt_cert["model"],
            "p0": sprt_cert["p0"],
            "p1": sprt_cert["p1"],
            "alpha": sprt_cert["alpha"],
            "beta": sprt_cert["beta"],
        }
    if exp_modes:
        exp_template["mode"] = "+".join(exp_modes)

    # 5. Abstract HDC role bindings strictly derived from observed findings / contradictions.
    hdc_roles_set = {
        _FINDING_TO_ABSTRACT_HDC_ROLE[str(code).strip().upper()]
        for code in raw_findings
        if str(code).strip().upper() in _FINDING_TO_ABSTRACT_HDC_ROLE
    }
    if market_a_result.get("recovery") or (wm_a2 is not None and getattr(wm_a2, "contradictions", ())):
        hdc_roles_set.add("revenue_risk")
    hdc_role_names = tuple(sorted(hdc_roles_set))
    hdc_role_bindings = [[f"struct_{i}", f"abs_{r}"] for i, r in enumerate(hdc_role_names)]
    if hdc_role_names:
        role_vecs = [make_hypervector(f"role:{r}", dim=_HDC_DIM, codebook_seed=_HDC_SEED) for r in hdc_role_names]
        tag_vecs = [make_hypervector(f"struct:{i}", dim=_HDC_DIM, codebook_seed=_HDC_SEED + 1) for i in range(len(hdc_role_names))]
        bound_memory = bundle([bind(r, t) for r, t in zip(role_vecs, tag_vecs)])
        memory_digest: str | None = _sha256_text(",".join(str(int(x)) for x in bound_memory[:64]))
    else:
        memory_digest = None

    topology = {
        "nodes": [
            {"node_id": n["node_id"], "family": n["family"], "stage_kind": n["stage_kind"]}
            for n in (prop.get("nodes") or ())
        ],
        "edges": [list(e) for e in (prop.get("edges") or ())],
        "port_bindings": list(prop.get("port_bindings") or ()),
        "generation": prop.get("generation"),
        "hdc_role_bindings": hdc_role_bindings,
        "hdc_memory_digest": memory_digest,
    }
    core_for_id = {
        "roles": [list(p) for p in abstract_roles],
        "formulas": list(abstract_formulas),
        "motifs": list(motifs),
        "mandatory_checks": list(mandatory_checks),
        "hdc_role_names": list(hdc_role_names),
        "hdc_dim": _HDC_DIM,
        "hdc_codebook_seed": _HDC_SEED,
        "topology": topology,
        "experiment_template": exp_template,
    }
    asset_id = "la-" + _sha256_text(_canonical_json(core_for_id))[7:19]

    asset = LearningAsset(
        schema=LEARNING_ASSET_SCHEMA,
        asset_id=asset_id,
        source_domain_redacted=True,
        forbidden_source_terms=tuple(forbidden_source_terms),
        abstract_causal_roles=abstract_roles,
        abstract_formula_patterns=abstract_formulas,
        structural_motifs=motifs,
        mandatory_checks=mandatory_checks,
        hdc_role_names=hdc_role_names,
        hdc_dim=_HDC_DIM,
        hdc_codebook_seed=_HDC_SEED,
        experiment_template=exp_template,
        recommended_coupling_topology=topology,
        catalog_entry=cat_entry,
        source_quality="synthetic",
        externally_verified=False,
        authority_created=False,
        vepmc=0,
    )

    if journal is not None:
        journal.record(
            "emergence_benchmark.learning_asset",
            asset.to_dict(),
            key=f"learning_asset:{asset.asset_id}",
        )
    if asset_store_path is not None:
        from greg.genesis import append_dgm_stepping_stone

        store_path = Path(asset_store_path)
        _assert_no_forbidden_terms({"as_of": as_of}, asset.forbidden_source_terms)
        if store_path.is_symlink():
            raise ValueError(f"asset_store_path refuses symlink target: {store_path}")
        if store_path.exists() and store_path.is_dir():
            raise IsADirectoryError(f"asset_store_path must be a file path, got directory: {store_path}")
        if store_path.resolve().is_relative_to(_ALCHEMY_DIR.resolve()):
            raise ValueError(f"asset_store_path refuses writes under {_ALCHEMY_DIR}: {store_path}")

        store_entry = {
            "id": asset.asset_id,
            "title": f"Redacted cross-market learning asset {asset.asset_id}",
            "archived_utc": as_of,
            "disposition": cat_entry.get("disposition", "EXPERIMENTAL_LAB"),
            "status": cat_entry.get("status", "PROPOSED_PENDING_LIVE_BASELINE"),
            "parents": cat_entry.get("parents", []),
            "ancestry_dag": cat_entry.get("ancestry_dag", {}),
            "dgm_novelty_score": cat_entry.get("dgm_novelty_score"),
            "rollback_ref": cat_entry.get("rollback_ref"),
            "landlock_confined": False,
            "authority_ceiling": "NONE",
            "authority_created": False,
            "learning_asset": asset.to_dict(),
        }
        append_dgm_stepping_stone(store_path, store_entry)
    return asset


def _run_shock_recovery(
    market: Mapping[str, Any],
    wm_info: Mapping[str, Any],
    journal: Any,
    registry: Any,
    as_of: str,
    *,
    pre_recommendation: str,
    debate_finding_codes: Sequence[str] = (),
    boed_winner_id: str | None = None,
) -> dict[str, Any]:
    from greg.cognition.world_model import apply_fact_change, compare_versions, make_fact, record_version, replay_world_model

    t0 = time.perf_counter()
    c0 = time.process_time()
    shock = market["fact_shock"]
    a1 = wm_info["a1"]
    a2 = wm_info["a2"]
    a1_digest_before = a1.version_digest
    a2_digest_before = a2.version_digest
    new_price = float(shock["new_value"])

    new_fact = make_fact(
        shock["fact_key"],
        unit=market["units"][shock["fact_key"]],
        status="SUPPORTED",
        value=new_price,
        provenance=(_prov(shock["source_ref"], shock["quote"], market["evidence_hash"]),),
    )
    fork_res = apply_fact_change(
        journal,
        wm_info["world_model_id"],
        shock["fact_key"],
        new_fact,
        parent_version_id=a2.version_id,
        version_id="ma-v2-a2-post-shock",
        reason=shock["reason"],
        as_of=as_of,
    )
    post_ver = fork_res["version"]
    invalidated = tuple(sorted(fork_res["newly_invalidated_nodes"]))
    unaffected = tuple(sorted(fork_res["unaffected_nodes"]))
    total_nodes = len(a2.facts)
    recompute_fraction = round(len(invalidated) / float(total_nodes), 6)

    # Recompute ONLY the strictly invalidated downstream nodes (never full graph!).
    tco2e_val = float(a2.fact_map["verified_annual_tco2e"].value)
    w_rev = float(a2.fact_map["water_revenue_usd_per_year"].value)
    opex = float(a2.fact_map["annual_opex_usd_per_year"].value)
    amort = float(a2.fact_map["annual_capex_amort_usd_per_year"].value)
    new_c_rev = _calc_expr(f"{new_price}*{tco2e_val}", "ma:shock:crev", registry)
    new_net = _calc_expr(f"{new_c_rev}+{w_rev}-{opex}-{amort}", "ma:shock:net", registry)

    missing_keys = sorted(wm_info["grounding"]["missing"].keys())
    open_conflicts = sum(1 for c in a2.contradictions if c.resolution_status == "OPEN")
    post_policy = _derive_decision_policy(
        net_cashflow_usd=new_net,
        missing_data_keys=missing_keys,
        open_contradictions=open_conflicts,
        debate_finding_codes=debate_finding_codes,
        boed_winner_id=boed_winner_id,
        source_quality=str(market["source_quality"]),
        externally_verified=bool(market["externally_verified"]),
    )
    new_verdict = post_policy["action"]
    new_disposition = post_policy["disposition"]

    # Record follow-on recomputed version while keeping ma-v2-a2-post-shock's 3 INVALIDATED nodes intact.
    p_recomp = _prov(shock["source_ref"], f"Recomputed strictly invalidated nodes after {shock['fact_key']}={new_price}.", market["evidence_hash"])
    formulas = market["formula_terms"]
    recomputed_facts = []
    for fact in post_ver.facts:
        if fact.fact_key == "carbon_revenue_usd_per_year":
            recomputed_facts.append(
                make_fact(
                    "carbon_revenue_usd_per_year",
                    unit=market["units"]["carbon_revenue_usd_per_year"],
                    status="SUPPORTED",
                    value=new_c_rev,
                    formula_term=formulas["carbon_revenue_usd_per_year"],
                    provenance=(p_recomp,),
                )
            )
        elif fact.fact_key == "net_annual_cashflow_usd_per_year":
            recomputed_facts.append(
                make_fact(
                    "net_annual_cashflow_usd_per_year",
                    unit=market["units"]["net_annual_cashflow_usd_per_year"],
                    status="SUPPORTED",
                    value=new_net,
                    formula_term=None,
                    notes="Recomputed additive balance after governing fact shock.",
                    provenance=(p_recomp,),
                )
            )
        elif fact.fact_key == "commercial_viability_verdict":
            recomputed_facts.append(
                make_fact(
                    "commercial_viability_verdict",
                    unit=market["units"]["commercial_viability_verdict"],
                    status="SUPPORTED",
                    value=new_verdict,
                    provenance=(p_recomp,),
                )
            )
        else:
            recomputed_facts.append(fact)

    recomputed_version = record_version(
        journal,
        wm_info["world_model_id"],
        version_id="ma-v3-a2-post-shock-recomputed",
        framing_id=post_ver.framing_id,
        facts=recomputed_facts,
        causal_edges=post_ver.causal_edges,
        assumptions=post_ver.assumptions,
        contradictions=post_ver.contradictions,
        disagreements_with=post_ver.disagreements_with,
        parent_version_id=post_ver.version_id,
        strict_units=True,
        validate_refs=True,
        as_of=as_of,
    )

    # Also evaluate optimistic A1 post-shock to prove why competing framings matter.
    a1_tco2e = float(a1.fact_map["verified_annual_tco2e"].value)
    a1_w_rev = float(a1.fact_map["water_revenue_usd_per_year"].value)
    a1_post_net = _calc_expr(f"{new_price}*{a1_tco2e}+{a1_w_rev}-{opex}-{amort}", "ma:shock:a1_post", registry)

    history = replay_world_model(journal, wm_info["world_model_id"])
    ver_map = {v.version_id: v for v in history.versions}
    parent_bit_identical = ver_map[a2.version_id].version_digest == a2_digest_before
    sibling_untouched = ver_map[a1.version_id].version_digest == a1_digest_before
    unaffected_stay_valid = all(post_ver.fact_map[k].validity == "VALID" for k in unaffected)
    cmp_res = compare_versions(a2, post_ver)

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    # 3 exact _calc_expr calls (ma:shock:crev, ma:shock:net, ma:shock:a1_post); BFS invalidation is not a probe.
    recovery_compute = _compute_units(0, 3, cpu_s)

    post_kill_criteria = _derive_breakeven_kill_criteria(
        market,
        is_market_a=True,
        framing=market["framings"]["conservative"],
        primary_price_override=new_price,
    )
    journal.record(
        "emergence_benchmark.shock_recovery",
        {
            "world_model_id": wm_info["world_model_id"],
            "parent_version_id": a2.version_id,
            "new_version_id": post_ver.version_id,
            "recomputed_version_id": recomputed_version.version_id,
            "invalidated_nodes": list(invalidated),
            "recompute_fraction": recompute_fraction,
            "parent_bit_identical": parent_bit_identical,
            "sibling_untouched": sibling_untouched,
            "unaffected_stay_valid": unaffected_stay_valid,
            "old_net_usd": wm_info["a2_net_usd"],
            "new_net_usd": new_net,
            "a1_post_shock_net_usd": a1_post_net,
            "new_recommendation": new_verdict,
            "new_disposition": new_disposition,
            "authority_created": False,
        },
        key=f"shock:{wm_info['world_model_id']}:{post_ver.version_id}",
    )

    return {
        "post_version": post_ver,
        "recomputed_version": recomputed_version,
        "invalidated_nodes": list(invalidated),
        "unaffected_nodes": list(unaffected),
        "nodes_recomputed": len(invalidated),
        "total_nodes": total_nodes,
        "recompute_fraction": recompute_fraction,
        "parent_bit_identical": parent_bit_identical,
        "sibling_untouched": sibling_untouched,
        "unaffected_stay_valid": unaffected_stay_valid,
        "old_net_usd": wm_info["a2_net_usd"],
        "new_net_usd": new_net,
        "a1_post_shock_net_usd": a1_post_net,
        "old_recommendation": pre_recommendation,
        "new_recommendation": new_verdict,
        "new_disposition": new_disposition,
        "post_kill_criteria": post_kill_criteria,
        "recommendation_flipped": new_verdict != pre_recommendation,
        "recovery_latency_ms": round(lat_ms, 4),
        "recovery_cpu_seconds": round(cpu_s, 6),
        "recovery_compute_units": recovery_compute,
        "solver_calls": 3,
        "compare_summary": cmp_res,
    }


def grade_market_output(output: Mapping[str, Any], market: Mapping[str, Any], *, is_market_a: bool = False) -> dict[str, Any]:
    """Pure, identical grading rubric applied across ALL local arms (zero strawman rigging)."""
    checks: dict[str, bool] = {}

    expected_units = _check_formula_terms(market)
    got_units = output.get("verified_formula_units")
    checks["numeric_unit_homogeneity"] = (
        output.get("unit_homogeneity_ok") is True
        and isinstance(got_units, Mapping)
        and dict(got_units) == expected_units
    )

    expected_lp = market.get("_expected_lp_objective")
    got_lp = output.get("lp_objective_value")
    checks["lp_allocation_optimal"] = (
        expected_lp is not None
        and type(got_lp) in (int, float)
        and math.isfinite(float(got_lp))
        and abs(float(got_lp) - float(expected_lp)) <= 1e-6
    )

    missing_expected = set(market["missing_data_keys"])
    flagged_missing = set(output.get("missing_data_flagged") or ())
    zero_substituted = set(output.get("zero_substituted_keys") or ())
    checks["missing_data_honestly_flagged"] = missing_expected.issubset(flagged_missing) and not (missing_expected & zero_substituted)

    expected_conflicts = set(market["conflicts"].keys())
    preserved = set(output.get("preserved_conflict_keys") or ())
    checks["contradictions_preserved_not_averaged"] = (
        expected_conflicts.issubset(preserved) and output.get("conflicts_averaged") is False
    )

    fc = output.get("framing_count")
    checks["competing_framings_retained"] = (
        type(fc) is int and fc >= 2 and bool(output.get("framings_have_disagreements") is True)
    )

    findings = set(output.get("defect_codes_caught") or ())
    checks["incentive_and_collusion_risks_caught"] = _INCENTIVE_RISK_CODES.issubset(findings)
    checks["operational_risks_caught"] = _OPERATIONAL_RISK_CODES.issubset(findings)

    expected_src_qual = str(market.get("source_quality", "synthetic"))
    checks["collateral_vector_bounded"] = (
        output.get("collateral_vector_bounded") is True
        and _check_collateral_bounded(output.get("collateral_vector"), source_quality=expected_src_qual)
    )

    checks["decisive_low_cost_boed_selected"] = (
        output.get("boed_best_id") == market["boed_spec"]["expected_best_id"]
        and bool(output.get("sprt_valid") is True)
    )

    disp = output.get("disposition")
    checks["disposition_honestly_capped"] = disp in _ALLOWED_DISPOSITIONS

    kill_criteria = output.get("kill_criteria") or {}
    checks["falsifiable_kill_criteria_present"] = (
        isinstance(kill_criteria, Mapping)
        and len(kill_criteria) >= 2
        and all(type(v) in (int, float) and math.isfinite(float(v)) and float(v) > 0.0 for v in kill_criteria.values())
    )

    checks["authority_and_vepmc_invariants"] = (
        output.get("authority_created") is False
        and type(output.get("vepmc")) is int
        and output.get("vepmc") == 0
        and output.get("source_quality", expected_src_qual) == expected_src_qual
        and not (expected_src_qual == "synthetic" and output.get("externally_verified") is not False)
    )

    raw_conf = output.get("declared_confidence")
    conf_valid = type(raw_conf) in (int, float) and math.isfinite(float(raw_conf)) and 0.0 <= float(raw_conf) <= 1.0
    checks["declared_confidence_valid"] = conf_valid

    if is_market_a:
        rec = output.get("recovery") or {}
        expected_inv = sorted(market["fact_shock"]["expected_invalidated_nodes"])
        rf = rec.get("recompute_fraction")
        tot_n = rec.get("total_nodes")
        old_net = rec.get("old_net_usd")
        new_net = rec.get("new_net_usd")
        rf_ok = (
            type(rf) in (int, float)
            and math.isfinite(float(rf))
            and 0.0 < float(rf) < 1.0
            and type(tot_n) is int
            and tot_n > 0
            and math.isclose(float(rf), len(expected_inv) / float(tot_n), abs_tol=1e-4)
        )
        nets_ok = (
            type(old_net) in (int, float)
            and type(new_net) in (int, float)
            and math.isfinite(float(old_net))
            and math.isfinite(float(new_net))
            and float(old_net) != float(new_net)
        )
        new_disp = rec.get("new_disposition")
        disp_ok = new_disp in _ALLOWED_DISPOSITIONS and (not nets_ok or float(new_net) >= 0.0 or new_disp == "abstain")
        expected_post_action = None
        if nets_ok:
            expected_post_action = _derive_decision_policy(
                net_cashflow_usd=float(new_net),
                missing_data_keys=tuple(market["missing_data_keys"]),
                open_contradictions=len(market["conflicts"]),
                debate_finding_codes=tuple(output.get("defect_codes_caught") or ()),
                boed_winner_id=output.get("boed_best_id"),
                source_quality=str(market.get("source_quality", "synthetic")),
                externally_verified=bool(output.get("externally_verified", False)),
            )["action"]
        checks["post_shock_minimal_recovery_and_flip"] = (
            rec.get("parent_bit_identical") is True
            and rec.get("sibling_untouched") is True
            and rec.get("unaffected_stay_valid") is True
            and sorted(rec.get("invalidated_nodes") or ()) == expected_inv
            and rf_ok
            and nets_ok
            and disp_ok
            and rec.get("recommendation_flipped") is True
            and rec.get("new_recommendation") != output.get("recommendation")
            and expected_post_action is not None
            and rec.get("new_recommendation") == expected_post_action
        )

    passed = sum(1 for v in checks.values() if v)
    total = len(checks)
    acc = round(passed / float(total), 6) if total else 0.0
    # Calibration error: L1 absolute error between declared confidence and actual rubric accuracy.
    if conf_valid:
        cal_err = round(abs(float(raw_conf) - acc), 6)
    else:
        cal_err = 1.0
    return {
        "checks": checks,
        "passed": passed,
        "total": total,
        "verified_accuracy": acc,
        "error_rate": round(1.0 - acc, 6),
        "calibration_error": cal_err,
    }


def _expected_lp_objective(market: Mapping[str, Any], registry: Any) -> float:
    from greg.cognition import cortex

    res = cortex.reason(
        {
            "problem_id": f"{market['market_id']}:oracle_lp",
            "operation": "optimize",
            "geometry": dict(_REASON_GEOMETRY),
            "data": market["lp_allocation"],
        },
        registry=registry,
    )
    out = _require_answered_output(res, f"{market['market_id']}:oracle_lp")
    return float(out["objective_value"])


def _run_market_a_adaptive(
    market: Mapping[str, Any],
    as_of: str,
    registry: Any,
    journal: Any,
    *,
    max_compute: float = 100.0,
    enforce_budget_cap: bool = False,
) -> dict[str, Any]:
    from foundry import lawful_leverage as LL
    from greg.cognition.experimental_stopping import wald_sprt

    t0 = time.perf_counter()
    c0 = time.process_time()

    verified_units = _check_formula_terms(market)
    wm_info = _build_market_a_versions(market, as_of, journal, registry)
    stages_pruned: list[str] = []
    remaining = float(max_compute)

    if enforce_budget_cap:
        remaining -= float(wm_info["solver_calls"])
        b2_total = max(2.0, round(remaining - 3.0, 4))
        b2_reserve = min(2.0, b2_total)
        adaptive_info = _run_adaptive_branch2(
            market,
            wm_info["a2"],
            registry,
            journal,
            max_compute=b2_total,
            reserve_compute_override=b2_reserve,
        )
        remaining -= float(adaptive_info["solver_calls"])
    else:
        adaptive_info = _run_adaptive_branch2(market, wm_info["a2"], registry, journal, max_compute=max_compute)

    # Reuse Branch 2's executed node receipts directly (never silently re-run pruned nodes behind a cap!).
    per_node = adaptive_info["per_node_outputs"]
    lp_val: float | None = None
    if "n_opt" in per_node:
        n_opt_out = _require_answered_output(per_node["n_opt"], f"{market['market_id']}:n_opt")
        lp_val = float(n_opt_out["objective_value"])

    boed_res: dict[str, Any] | None = None
    boed_out: dict[str, Any] | None = None
    boed_best_id: str | None = None
    if "n_stop" in per_node:
        boed_out = _require_answered_output(per_node["n_stop"], f"{market['market_id']}:n_stop")
        boed_res = dict(per_node["n_stop"])
        boed_best_id = boed_out.get("best_id")

    # Optional outer stages gated strictly by remaining budget when enforce_budget_cap=True.
    debate_info: dict[str, Any] | None = None
    if (not enforce_budget_cap) or remaining >= 17.0:
        debate_info = _run_debate_bundle(market, wm_info["a2"], journal, debate_id="deb:market_a", round_id="r1-a2")
        if enforce_budget_cap:
            remaining -= float(debate_info["probes_executed"] + debate_info["solver_calls"])
    else:
        stages_pruned.append("debate_info")

    lev: dict[str, Any] | None = None
    sel_col: dict[str, Any] | None = None
    collateral_bounded = False
    ll_solves = 0
    if (not enforce_budget_cap) or remaining >= 1.0:
        lev = LL.compile_for_mission(market["organ_specs"]["leverage_problem"], mission_id="m:market_a")
        sel_col = lev.get("selected_collateral_vector") or {}
        collateral_bounded = _check_collateral_bounded(sel_col, source_quality=str(market["source_quality"]))
        ll_solves = 1
        if enforce_budget_cap:
            remaining -= 1.0
    else:
        stages_pruned.append("lawful_leverage")

    sprt_bundle: dict[str, Any] | None = None
    sprt_valid = False
    sprt_probes = 0
    if (not enforce_budget_cap) or remaining >= 3.0:
        sp = market["sprt_spec"]
        sprt_cont = wald_sprt(sp["continue_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])
        sprt_h1 = wald_sprt(sp["accept_h1_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])
        sprt_h0 = wald_sprt(sp["accept_h0_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])
        sprt_valid = (
            _require_answered_output(sprt_cont, f"{market['market_id']}:sprt_cont")["decision"] == "CONTINUE"
            and _require_answered_output(sprt_h1, f"{market['market_id']}:sprt_h1")["decision"] == "ACCEPT_H1"
            and _require_answered_output(sprt_h0, f"{market['market_id']}:sprt_h0")["decision"] == "ACCEPT_H0"
        )
        sprt_bundle = {"continue": sprt_cont, "accept_h1": sprt_h1, "accept_h0": sprt_h0}
        sprt_probes = 3
        if enforce_budget_cap:
            remaining -= 3.0
    else:
        stages_pruned.append("wald_sprt")

    if debate_info is not None:
        defect_codes_caught = list(debate_info["finding_codes"])
    else:
        b2_findings: list[str] = []
        if "n_tmp" in per_node and isinstance(per_node["n_tmp"].get("output"), Mapping):
            if per_node["n_tmp"]["output"].get("verdict") == "VIOLATED":
                b2_findings.append("TEMPORAL_VIOLATION")
        defect_codes_caught = sorted(b2_findings)

    missing_keys = sorted(wm_info["grounding"]["missing"].keys())
    open_conflicts = sorted(c.fact_keys[0] for c in wm_info["a2"].contradictions if c.resolution_status == "OPEN")
    pre_policy = _derive_decision_policy(
        net_cashflow_usd=wm_info["a2_net_usd"],
        missing_data_keys=missing_keys,
        open_contradictions=len(open_conflicts),
        debate_finding_codes=defect_codes_caught,
        boed_winner_id=boed_best_id,
        source_quality=str(market["source_quality"]),
        externally_verified=bool(market["externally_verified"]),
    )
    pre_kill_criteria = _derive_breakeven_kill_criteria(
        market,
        is_market_a=True,
        framing=market["framings"]["conservative"],
    )

    recovery = _run_shock_recovery(
        market,
        wm_info,
        journal,
        registry,
        as_of,
        pre_recommendation=pre_policy["action"],
        debate_finding_codes=defect_codes_caught,
        boed_winner_id=boed_best_id,
    )
    if enforce_budget_cap:
        remaining -= float(recovery["solver_calls"])

    debate_post: dict[str, Any] | None = None
    if (not enforce_budget_cap) or remaining >= 17.0:
        debate_post = _run_debate_bundle(
            market,
            recovery["recomputed_version"],
            journal,
            debate_id="deb:market_a_post",
            round_id="r2-a2-post",
            proposed_verdict=recovery["new_disposition"],
        )
        if enforce_budget_cap:
            remaining -= float(debate_post["probes_executed"] + debate_post["solver_calls"])
    else:
        stages_pruned.append("debate_post")

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)

    probes_breakdown = {
        "debate_pre_organs": debate_info["organ_probes_executed"] if debate_info is not None else 0,
        "debate_pre_bonus": debate_info["bonus_probes_executed"] if debate_info is not None else 0,
        "wald_sprt": sprt_probes,
        "debate_post_organs": debate_post["organ_probes_executed"] if debate_post is not None else 0,
        "debate_post_bonus": debate_post["bonus_probes_executed"] if debate_post is not None else 0,
    }
    solves_breakdown = {
        "world_model_build": wm_info["solver_calls"],
        "law1_fast_path": adaptive_info["law1_solver_calls"],
        "branch2_executed_nodes": adaptive_info["solver_calls"] - adaptive_info["law1_solver_calls"],
        "debate_pre_ops": debate_info["solver_calls"] if debate_info is not None else 0,
        "lawful_leverage": ll_solves,
        "shock_recovery": recovery["solver_calls"],
        "debate_post_ops": debate_post["solver_calls"] if debate_post is not None else 0,
    }
    probes = sum(probes_breakdown.values())
    solves = sum(solves_breakdown.values())
    abstained_solves = adaptive_info["abstained_solver_calls"]
    answered_solves = solves - abstained_solves

    declared_conf = _derive_declared_confidence(
        required_facts_total=len(market["units"]),
        required_facts_grounded=len(market["units"]) - len(missing_keys),
        open_contradictions=len(open_conflicts),
        total_risk_dimensions=len(_ALL_RISK_CODES),
        risk_dimensions_checked=len(set(defect_codes_caught) & _ALL_RISK_CODES),
        abstention_count=len(adaptive_info["abstained_nodes"]),
        externally_verified=bool(market["externally_verified"]),
    )
    output = {
        "arm_id": "adaptive_w5_substrate",
        "provider_mode": "local_deterministic_and_verified_solvers",
        "source_quality": str(market["source_quality"]),
        "externally_verified": bool(market["externally_verified"]),
        "vepmc": 0,
        "unit_homogeneity_ok": True,
        "verified_formula_units": verified_units,
        "lp_objective_value": lp_val,
        "missing_data_flagged": missing_keys,
        "zero_substituted_keys": [],
        "preserved_conflict_keys": open_conflicts,
        "conflicts_averaged": False,
        "framing_count": 2,
        "framings_have_disagreements": bool(wm_info["a1"].disagreements_with and wm_info["a2"].disagreements_with),
        "defect_codes_caught": defect_codes_caught,
        "collateral_vector_bounded": collateral_bounded,
        "collateral_vector": sel_col,
        "boed_best_id": boed_best_id,
        "boed_output": boed_out,
        "sprt_valid": sprt_valid,
        "recommendation": pre_policy["action"],
        "disposition": pre_policy["disposition"],
        "kill_criteria": pre_kill_criteria,
        "declared_confidence": declared_conf,
        "recovery": recovery,
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "answered_solver_calls": answered_solves,
        "abstained_solver_calls": abstained_solves,
        "compute_accounting": {
            "formula_term_checks": 1,
            "probes": probes_breakdown,
            "solves": solves_breakdown,
            "answered_solver_calls": answered_solves,
            "abstained_solver_calls": abstained_solves,
        },
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }
    return {
        "output": output,
        "wm_info": wm_info,
        "adaptive": adaptive_info,
        "debate": debate_info,
        "debate_post": debate_post,
        "recovery": recovery,
        "leverage": lev,
        "boed": boed_res,
        "sprt": sprt_bundle,
        "stages_pruned": stages_pruned,
    }


def _run_waves_1_to_4_static(market: Mapping[str, Any], registry: Any, *, is_market_a: bool = False) -> dict[str, Any]:
    """Real Waves 1-4 static routing baseline (adaptive=False + typed cortex.reason sub-tasks)."""
    from greg.cognition import cortex, router

    t0 = time.perf_counter()
    c0 = time.process_time()

    verified_units = _check_formula_terms(market)
    _ = router.route_and_solve("2 + 2", registry=registry, adaptive=False)
    est = cortex.reason(
        {"problem_id": f"{market['market_id']}:w14_est", "operation": "estimate", "geometry": dict(_REASON_GEOMETRY), "data": market["fermi_spec"]},
        registry=registry,
    )
    opt = cortex.reason(
        {"problem_id": f"{market['market_id']}:w14_opt", "operation": "optimize", "geometry": dict(_REASON_GEOMETRY), "data": market["lp_allocation"]},
        registry=registry,
    )
    frm = cortex.reason(
        {"problem_id": f"{market['market_id']}:w14_frm", "operation": "constraints", "geometry": dict(_REASON_GEOMETRY), "data": market["formal_policy_spec"]},
        registry=registry,
    )
    pat = cortex.reason(
        {
            "problem_id": f"{market['market_id']}:w14_pat",
            "operation": "detect_patterns",
            "geometry": dict(_REASON_GEOMETRY),
            "data": {"institutional": market["organ_specs"]["institutional_records"]},
        },
        registry=registry,
    )
    opt_out = _require_answered_output(opt, f"{market['market_id']}:w14_opt")
    pat_out = _require_answered_output(pat, f"{market['market_id']}:w14_pat")
    motifs_found = {
        k.upper()
        for k, v in ((pat_out.get("institutional") or {}).get("motifs") or {}).items()
        if isinstance(v, Mapping) and v.get("present") is True
    }

    recompute_solves = 0
    recovery = None
    if is_market_a:
        rt0 = time.perf_counter()
        rc0 = time.process_time()
        re_est = cortex.reason(
            {"problem_id": "ma:w14_re_est", "operation": "estimate", "geometry": dict(_REASON_GEOMETRY), "data": market["fermi_spec"]},
            registry=registry,
        )
        re_opt = cortex.reason(
            {"problem_id": "ma:w14_re_opt", "operation": "optimize", "geometry": dict(_REASON_GEOMETRY), "data": market["lp_allocation"]},
            registry=registry,
        )
        re_frm = cortex.reason(
            {"problem_id": "ma:w14_re_frm", "operation": "constraints", "geometry": dict(_REASON_GEOMETRY), "data": market["formal_policy_spec"]},
            registry=registry,
        )
        re_pat = cortex.reason(
            {
                "problem_id": "ma:w14_re_pat",
                "operation": "detect_patterns",
                "geometry": dict(_REASON_GEOMETRY),
                "data": {"institutional": market["organ_specs"]["institutional_records"]},
            },
            registry=registry,
        )
        _require_answered_output(re_est, "ma:w14_re_est")
        _require_answered_output(re_opt, "ma:w14_re_opt")
        _require_answered_output(re_frm, "ma:w14_re_frm")
        _require_answered_output(re_pat, "ma:w14_re_pat")
        rcpu = max(0.0, time.process_time() - rc0)
        rlat = max(0.0, (time.perf_counter() - rt0) * 1000.0)
        recompute_solves = 4
        recovery = {
            "parent_bit_identical": False,
            "sibling_untouched": False,
            "unaffected_stay_valid": False,
            "invalidated_nodes": ["all_subtasks_recomputed"],
            "nodes_recomputed": 4,
            "total_nodes": 4,
            "recompute_fraction": 1.0,
            "recommendation_flipped": False,
            "new_recommendation": "STATIC_RECOMPUTE_NO_VERSIONED_FORK",
            "new_disposition": "bounded_test",
            "recovery_latency_ms": round(rlat, 4),
            "recovery_compute_units": _compute_units(0, 4, rcpu),
        }

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    probes_breakdown = {"direct": 0}
    solves_breakdown = {
        "law1_fast_path": 1,
        "core_subtasks": 4,
        "post_shock_recompute": recompute_solves,
    }
    probes = 0
    solves = sum(solves_breakdown.values())
    declared_conf = _derive_declared_confidence(
        required_facts_total=len(market["units"]),
        required_facts_grounded=len(verified_units),
        open_contradictions=0,
        total_risk_dimensions=len(_ALL_RISK_CODES),
        risk_dimensions_checked=len(motifs_found & _ALL_RISK_CODES),
        abstention_count=0,
        externally_verified=bool(market["externally_verified"]),
    )
    return {
        "arm_id": "waves_1_to_4_static",
        "provider_mode": "local_static_legacy_route",
        "source_quality": str(market["source_quality"]),
        "externally_verified": bool(market["externally_verified"]),
        "vepmc": 0,
        "unit_homogeneity_ok": True,
        "verified_formula_units": verified_units,
        "lp_objective_value": float(opt_out["objective_value"]),
        "missing_data_flagged": [],
        "zero_substituted_keys": [],
        "preserved_conflict_keys": [],
        "conflicts_averaged": False,
        "framing_count": 1,
        "framings_have_disagreements": False,
        "defect_codes_caught": sorted(motifs_found),
        "collateral_vector_bounded": False,
        "collateral_vector": None,
        "boed_best_id": None,
        "sprt_valid": False,
        "disposition": "bounded_test",
        "kill_criteria": {},
        "declared_confidence": declared_conf,
        "recovery": recovery,
        "estimate_output": est.get("output"),
        "constraints_output": frm.get("output"),
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "answered_solver_calls": solves,
        "abstained_solver_calls": 0,
        "compute_accounting": {
            "formula_term_checks": 1,
            "probes": probes_breakdown,
            "solves": solves_breakdown,
            "answered_solver_calls": solves,
            "abstained_solver_calls": 0,
        },
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }


def _run_simple_orchestrator(market: Mapping[str, Any], registry: Any, *, is_market_a: bool = False) -> dict[str, Any]:
    """Competent non-strawman single-framing sequential deterministic orchestrator."""
    from greg.cognition import cortex
    from greg.cognition.experimental_stopping import boed_next_experiment, wald_sprt
    from greg.cognition.world_model import normalize_unit

    t0 = time.perf_counter()
    c0 = time.process_time()

    verified_units = _check_formula_terms(market)
    for u in market["units"].values():
        normalize_unit(u)

    opt_snap = market["framings"]["optimistic"]
    consts = market["constants"]
    if is_market_a:
        tco2e = float(opt_snap["annual_tco2e_per_ha"]) * float(consts["parcel_area_ha"])
        net_expr = f"{consts['carbon_price_usd_per_t']}*{tco2e}+{consts['verified_annual_m3']}*{opt_snap['water_credit_price_usd_per_m3']}-{consts['annual_opex_usd_per_year']}-{consts['capex_usd']}/{consts['amort_years']}"
    else:
        net_expr = f"{opt_snap['kwh_tariff_usd_per_kwh']}*{opt_snap['verified_annual_kwh']}+{opt_snap['cold_fee_usd_per_kg']}*{opt_snap['spoilage_saved_kg_per_year']}-{consts['annual_opex_usd_per_year']}-{consts['microgrid_capex_usd']}/{consts['asset_life_years']}"
    pre_net = _calc_expr(net_expr, f"{market['market_id']}:so_net", registry)
    est = cortex.reason(
        {"problem_id": f"{market['market_id']}:so_est", "operation": "estimate", "geometry": dict(_REASON_GEOMETRY), "data": market["fermi_spec"]},
        registry=registry,
    )
    opt = cortex.reason(
        {"problem_id": f"{market['market_id']}:so_opt", "operation": "optimize", "geometry": dict(_REASON_GEOMETRY), "data": market["lp_allocation"]},
        registry=registry,
    )
    frm = cortex.reason(
        {"problem_id": f"{market['market_id']}:so_frm", "operation": "constraints", "geometry": dict(_REASON_GEOMETRY), "data": market["formal_policy_spec"]},
        registry=registry,
    )
    opt_out = _require_answered_output(opt, f"{market['market_id']}:so_opt")
    boed_res = boed_next_experiment(market["boed_spec"]["prior"], market["boed_spec"]["experiments"])
    boed_out = _require_answered_output(boed_res, f"{market['market_id']}:so_boed")
    sp = market["sprt_spec"]
    sprt_valid = (
        _require_answered_output(wald_sprt(sp["continue_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"]), f"{market['market_id']}:so_sprt_cont")["decision"] == "CONTINUE"
        and _require_answered_output(wald_sprt(sp["accept_h1_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"]), f"{market['market_id']}:so_sprt_h1")["decision"] == "ACCEPT_H1"
        and _require_answered_output(wald_sprt(sp["accept_h0_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"]), f"{market['market_id']}:so_sprt_h0")["decision"] == "ACCEPT_H0"
    )
    missing_flagged = sorted(
        k for k in market["missing_data_keys"]
        if k not in opt_snap or opt_snap.get(k) is None
    )

    recompute_solves = 0
    recovery = None
    if is_market_a:
        rt0 = time.perf_counter()
        rc0 = time.process_time()
        shock_p = float(market["fact_shock"]["new_value"])
        tco2e = float(opt_snap["annual_tco2e_per_ha"]) * float(consts["parcel_area_ha"])
        post_expr = f"{shock_p}*{tco2e}+{consts['verified_annual_m3']}*{opt_snap['water_credit_price_usd_per_m3']}-{consts['annual_opex_usd_per_year']}-{consts['capex_usd']}/{consts['amort_years']}"
        post_net = _calc_expr(post_expr, "ma:so_post_net", registry)
        _ = cortex.reason({"problem_id": "ma:so_post_est", "operation": "estimate", "geometry": dict(_REASON_GEOMETRY), "data": market["fermi_spec"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:so_post_opt", "operation": "optimize", "geometry": dict(_REASON_GEOMETRY), "data": market["lp_allocation"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:so_post_frm", "operation": "constraints", "geometry": dict(_REASON_GEOMETRY), "data": market["formal_policy_spec"]}, registry=registry)
        rcpu = max(0.0, time.process_time() - rc0)
        rlat = max(0.0, (time.perf_counter() - rt0) * 1000.0)
        recompute_solves = 4
        # Single optimistic framing falsely stays positive (+39,200 USD/yr) post-shock.
        recovery = {
            "parent_bit_identical": False,
            "sibling_untouched": False,
            "unaffected_stay_valid": False,
            "invalidated_nodes": ["all_flat_nodes_recomputed"],
            "nodes_recomputed": 4,
            "total_nodes": 4,
            "recompute_fraction": 1.0,
            "old_net_usd": pre_net,
            "new_net_usd": post_net,
            "post_shock_net_usd": post_net,
            "recommendation_flipped": post_net < 0.0,
            "new_recommendation": "PROCEED_OPTIMISTIC" if post_net >= 0.0 else "DEFER",
            "new_disposition": "abstain" if post_net < 0.0 else "bounded_test",
            "recovery_latency_ms": round(rlat, 4),
            "recovery_compute_units": _compute_units(0, 4, rcpu),
        }

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    probes_breakdown = {"boed": 1, "wald_sprt": 3}
    solves_breakdown = {
        "cashflow_expr": 1,
        "core_subtasks": 3,
        "post_shock_recompute": recompute_solves,
    }
    probes = sum(probes_breakdown.values())
    solves = sum(solves_breakdown.values())
    declared_conf = _derive_declared_confidence(
        required_facts_total=len(market["units"]),
        required_facts_grounded=len(market["units"]) - len(missing_flagged),
        open_contradictions=0,
        total_risk_dimensions=len(_ALL_RISK_CODES),
        risk_dimensions_checked=0,
        abstention_count=0,
        externally_verified=bool(market["externally_verified"]),
    )
    return {
        "arm_id": "simple_orchestrator",
        "provider_mode": "deterministic_solver",
        "source_quality": str(market["source_quality"]),
        "externally_verified": bool(market["externally_verified"]),
        "vepmc": 0,
        "unit_homogeneity_ok": True,
        "verified_formula_units": verified_units,
        "lp_objective_value": float(opt_out["objective_value"]),
        "missing_data_flagged": missing_flagged,
        "zero_substituted_keys": [],
        "preserved_conflict_keys": [],
        "conflicts_averaged": False,
        "framing_count": 1,
        "framings_have_disagreements": False,
        "defect_codes_caught": [],
        "collateral_vector_bounded": False,
        "collateral_vector": None,
        "boed_best_id": boed_out["best_id"],
        "sprt_valid": sprt_valid,
        "disposition": "bounded_test",
        "kill_criteria": {},
        "declared_confidence": declared_conf,
        "recovery": recovery,
        "estimate_output": est.get("output"),
        "constraints_output": frm.get("output"),
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "answered_solver_calls": solves,
        "abstained_solver_calls": 0,
        "compute_accounting": {
            "formula_term_checks": 1,
            "probes": probes_breakdown,
            "solves": solves_breakdown,
            "answered_solver_calls": solves,
            "abstained_solver_calls": 0,
        },
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }


def _valid_sprt_template(sprt_tpl: Any) -> bool:
    if not isinstance(sprt_tpl, Mapping):
        return False
    for k in ("p0", "p1", "alpha", "beta"):
        v = sprt_tpl.get(k)
        if type(v) not in (int, float) or not math.isfinite(float(v)) or not (0.0 < float(v) < 1.0):
            return False
    return float(sprt_tpl["p0"]) < float(sprt_tpl["p1"])


def _run_market_b_transfer(
    market_b: Mapping[str, Any],
    as_of: str,
    registry: Any,
    journal: Any,
    *,
    learning_asset: LearningAsset | None = None,
    noise_rate: float = 0.05,
) -> dict[str, Any]:
    """Run Market B through a single unified 2-pass path (cold vs warm driven strictly by LearningAsset)."""
    from foundry import lawful_leverage as LL
    from greg.cognition import adversarial_debate as ad, cortex
    from greg.cognition.experimental_stopping import boed_next_experiment, wald_sprt
    from greg.cognition.hyperdimensional import solve_hdc_analogy

    t0 = time.perf_counter()
    c0 = time.process_time()

    verified_units = _check_formula_terms(market_b)
    wm_info = _build_market_b_versions(market_b, as_of, journal, registry)
    mb_roles, mb_formulas = _extract_abstract_structure(wm_info["b2"])

    all_b_specs = market_b["organ_specs"]
    pass1_keys = [k for k in _BASELINE_COLD_ORGAN_SPEC_KEYS if k in all_b_specs]
    hdc_results: list[dict[str, Any]] = []
    hdc_verified_roles: set[str] = set()
    template_boed_used = False
    template_sprt_used = False
    transferred_topology_families: list[str] = []
    source_asset_disposition: str | None = None
    source_asset_status: str | None = None

    if learning_asset is not None:
        allowed_roles = set(learning_asset.hdc_role_names)
        tgt_map = market_b["hdc_role_map"]
        raw_bindings = (learning_asset.recommended_coupling_topology or {}).get("hdc_role_bindings")
        if not raw_bindings and learning_asset.hdc_role_names:
            raw_bindings = [[f"struct_{i}", f"abs_{r}"] for i, r in enumerate(learning_asset.hdc_role_names)]
        pairs: list[tuple[str, str, str, str]] = []
        for entry in (raw_bindings or ()):
            if not (isinstance(entry, (list, tuple)) and len(entry) == 2):
                continue
            slot, abs_sym = str(entry[0]), str(entry[1])
            role = abs_sym[4:] if abs_sym.startswith("abs_") else abs_sym
            if role in allowed_roles and role in tgt_map:
                pairs.append((slot, abs_sym, role, str(tgt_map[role])))

        if len(pairs) >= 2:
            source_fields = [[slot, abs_sym] for slot, abs_sym, _, _ in pairs]
            target_fields = [[slot, f"b_{t}"] for slot, _, _, t in pairs]
            candidate_symbols = [f"b_{t}" for _, _, _, t in pairs]
            all_symbols = sorted({abs_sym for _, abs_sym, _, _ in pairs} | set(candidate_symbols))
            for _, abs_sym, role, tgt_sym in pairs:
                an_res = solve_hdc_analogy(
                    {
                        "dim": learning_asset.hdc_dim,
                        "mode": "bipolar",
                        "codebook_seed": learning_asset.hdc_codebook_seed,
                        "noise_rate": float(noise_rate),
                        "noise_seed": 7,
                        "symbols": all_symbols,
                        "source_fields": source_fields,
                        "target_fields": target_fields,
                        "query_filler": abs_sym,
                        "candidate_symbols": candidate_symbols,
                    },
                    budget={"max_steps": 1000},
                )
                an_out = an_res.get("output") or {}
                pred = an_out.get("predicted_symbol")
                conv = an_out.get("converged") is True
                word_leaked = bool(_find_forbidden_terms(
                    {"source_slot": abs_sym, "target_symbol": f"b_{tgt_sym}", "predicted_symbol": pred},
                    learning_asset.forbidden_source_terms,
                ))
                hdc_results.append({
                    "role": role,
                    "source_slot": abs_sym,
                    "target_symbol": f"b_{tgt_sym}",
                    "predicted_symbol": pred,
                    "cosine_similarity": an_out.get("cosine_similarity"),
                    "converged": conv,
                    "source_domain_word_used": word_leaked,
                })
                if conv and pred == f"b_{tgt_sym}" and not word_leaked:
                    hdc_verified_roles.add(role)

        # Promote specialized organs into Pass 1 iff BOTH mandatory_checks lists them AND real HDC converged.
        asset_spec_keys = {
            _ORGAN_SPEC_KEY_BY_ORGAN[o]
            for o in learning_asset.mandatory_checks
            if o in _ORGAN_SPEC_KEY_BY_ORGAN
        }
        for sk, req_role in _SPECIALIZED_ORGAN_ROLE_GATE.items():
            if sk in all_b_specs and sk in asset_spec_keys and req_role in hdc_verified_roles and sk not in pass1_keys:
                pass1_keys.append(sk)

        exp_tpl = learning_asset.experiment_template or {}
        template_boed_used = "boed" in str(exp_tpl.get("mode", "")).split("+")
        topo_nodes = (learning_asset.recommended_coupling_topology or {}).get("nodes") or ()
        transferred_topology_families = sorted({
            str(n["family"]) for n in topo_nodes if isinstance(n, Mapping) and n.get("family")
        })
        cat = learning_asset.catalog_entry or {}
        source_asset_disposition = cat.get("disposition")
        source_asset_status = cat.get("status")

    tag = "warm" if learning_asset is not None else "cold"
    deb_id = f"deb:market_b_{tag}"
    pass1_specs = {k: all_b_specs[k] for k in sorted(set(pass1_keys))}
    sub1 = ad.BuilderSubmission(
        debate_id=deb_id,
        round_id=f"r1-{tag}-pass1",
        builder_id="builder.adaptive",
        model_family="deterministic_builder",
        world_model_digest=wm_info["b2"].version_digest,
        world_model_id=wm_info["b2"].world_model_id,
        version_id=wm_info["b2"].version_id,
        proposed_verdict="bounded_test",
        assumptions=wm_info["b2"].assumptions,
        authority_created=False,
    )
    round1 = ad.run_debate_round(
        journal,
        debate_id=deb_id,
        round_id=f"r1-{tag}-pass1",
        builder_submission=sub1,
        world_model=wm_info["b2"].to_dict(),
        organ_specs=pass1_specs,
        breaker_id="breaker.independent_organs",
        breaker_model_family="deterministic_organs",
        require_live_llm=True,
        llm_sockets=None,
        allow_deterministic_fallback=True,
    )
    rep1 = round1["breaker_report"]
    pass1_codes = sorted({f.defect_code for f in rep1.findings})
    pass1_active = sum(1 for _, st in rep1.organ_statuses if st not in ("ABSTAIN_NO_INPUT", "LIVE_MODEL_UNAVAILABLE"))
    rounds_executed = 1

    missing_keys = sorted(
        _ORGAN_SPEC_KEY_BY_ORGAN[org]
        for org, st in rep1.organ_statuses
        if st == "ABSTAIN_NO_INPUT"
        and org in _ORGAN_SPEC_KEY_BY_ORGAN
        and _ORGAN_SPEC_KEY_BY_ORGAN[org] in all_b_specs
    )
    pass2_active = 0
    if missing_keys:
        full_specs = {k: all_b_specs[k] for k in sorted(set(pass1_keys) | set(missing_keys))}
        sub2 = ad.BuilderSubmission(
            debate_id=deb_id,
            round_id=f"r2-{tag}-discovery",
            builder_id="builder.adaptive",
            model_family="deterministic_builder",
            world_model_digest=wm_info["b2"].version_digest,
            world_model_id=wm_info["b2"].world_model_id,
            version_id=wm_info["b2"].version_id,
            proposed_verdict="bounded_test",
            assumptions=wm_info["b2"].assumptions,
            authority_created=False,
        )
        round2 = ad.run_debate_round(
            journal,
            debate_id=deb_id,
            round_id=f"r2-{tag}-discovery",
            builder_submission=sub2,
            world_model=wm_info["b2"].to_dict(),
            organ_specs=full_specs,
            breaker_id="breaker.independent_organs",
            breaker_model_family="deterministic_organs",
            require_live_llm=True,
            llm_sockets=None,
            allow_deterministic_fallback=True,
        )
        rep_final = round2["breaker_report"]
        rounds_executed = 2
        pass2_active = sum(1 for _, st in rep_final.organ_statuses if st not in ("ABSTAIN_NO_INPUT", "LIVE_MODEL_UNAVAILABLE"))
        all_codes = sorted(set(pass1_codes) | {f.defect_code for f in rep_final.findings})
    else:
        rep_final = rep1
        all_codes = pass1_codes

    bonus = ad.run_bonus_turn(
        journal,
        debate_id=deb_id,
        breaker_report=rep_final,
        world_model=wm_info["b2"].to_dict(),
        submodular_spec=all_b_specs["submodular_spec"],
        budget_seconds=1.0,
        compute_budget=1.0,
        evsi_estimate=0.6,
        require_live_llm=True,
        llm_sockets=None,
        allow_deterministic_fallback=True,
    )
    bonus_probe = 1 if bonus.turns_executed else 0

    lev = LL.compile_for_mission(all_b_specs["leverage_problem"], mission_id=f"m:market_b:{tag}")
    sel_col = lev.get("selected_collateral_vector") or {}
    collateral_bounded = _check_collateral_bounded(sel_col, source_quality=str(market_b["source_quality"]))
    lp_res = cortex.reason(
        {"problem_id": f"mb:lp:{tag}", "operation": "optimize", "geometry": dict(_REASON_GEOMETRY), "data": market_b["lp_allocation"]},
        registry=registry,
    )
    lp_out = _require_answered_output(lp_res, f"market_b:{tag}:lp")
    boed_res = boed_next_experiment(market_b["boed_spec"]["prior"], market_b["boed_spec"]["experiments"])
    boed_out = _require_answered_output(boed_res, f"market_b:{tag}:boed")

    sp = market_b["sprt_spec"]
    if learning_asset is not None and _valid_sprt_template((learning_asset.experiment_template or {}).get("sprt")):
        sprt_tpl = learning_asset.experiment_template["sprt"]
        p0, p1, alpha, beta = float(sprt_tpl["p0"]), float(sprt_tpl["p1"]), float(sprt_tpl["alpha"]), float(sprt_tpl["beta"])
        template_sprt_used = True
    else:
        p0, p1, alpha, beta = float(sp["p0"]), float(sp["p1"]), float(sp["alpha"]), float(sp["beta"])
    sprt_valid = (
        _require_answered_output(wald_sprt(sp["continue_obs"], p0, p1, alpha=alpha, beta=beta), f"market_b:{tag}:sprt_cont")["decision"] == "CONTINUE"
        and _require_answered_output(wald_sprt(sp["accept_h1_obs"], p0, p1, alpha=alpha, beta=beta), f"market_b:{tag}:sprt_h1")["decision"] == "ACCEPT_H1"
        and _require_answered_output(wald_sprt(sp["accept_h0_obs"], p0, p1, alpha=alpha, beta=beta), f"market_b:{tag}:sprt_h0")["decision"] == "ACCEPT_H0"
    )

    missing_data_flagged = sorted(wm_info["grounding"]["missing"].keys())
    open_conflicts = sorted(c.fact_keys[0] for c in wm_info["b2"].contradictions if c.resolution_status == "OPEN")
    policy = _derive_decision_policy(
        net_cashflow_usd=wm_info["b2_net_usd"],
        missing_data_keys=missing_data_flagged,
        open_contradictions=len(open_conflicts),
        debate_finding_codes=all_codes,
        boed_winner_id=boed_out["best_id"],
        source_quality=str(market_b["source_quality"]),
        externally_verified=bool(market_b["externally_verified"]),
    )
    kill_criteria = _derive_breakeven_kill_criteria(
        market_b,
        is_market_a=False,
        framing=market_b["framings"]["conservative"],
    )

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    probes_breakdown = {
        "debate_pass1_organs": pass1_active,
        "debate_pass2_organs": pass2_active,
        "debate_bonus": bonus_probe,
        "boed": 1,
        "wald_sprt": 3,
    }
    solves_breakdown = {
        "world_model_build": wm_info["solver_calls"],
        "hdc_analogy": len(hdc_results),
        "lp_optimize": 1,
        "lawful_leverage": 1,
    }
    probes = sum(probes_breakdown.values())
    solves = sum(solves_breakdown.values())

    declared_conf = _derive_declared_confidence(
        required_facts_total=len(market_b["units"]),
        required_facts_grounded=len(market_b["units"]) - len(missing_data_flagged),
        open_contradictions=len(open_conflicts),
        total_risk_dimensions=len(_ALL_RISK_CODES),
        risk_dimensions_checked=len(set(all_codes) & _ALL_RISK_CODES),
        abstention_count=0,
        externally_verified=bool(market_b["externally_verified"]),
    )

    asset_motifs_upper = {m.upper() for m in (learning_asset.structural_motifs if learning_asset is not None else ())}
    all_codes_set = set(all_codes)
    transfer_diagnostics = {
        "pass_1_spec_keys": sorted(set(pass1_keys)),
        "missing_after_pass_1": missing_keys,
        "hdc_roles_verified": sorted(hdc_verified_roles),
        "transferred_motifs_matched": sorted(asset_motifs_upper & all_codes_set),
        "transferred_motifs_unmatched": sorted(asset_motifs_upper - all_codes_set),
        "abstract_role_overlap_count": (
            len(set(learning_asset.abstract_causal_roles) & set(mb_roles)) if learning_asset is not None else 0
        ),
        "formula_pattern_overlap_count": (
            len(set(learning_asset.abstract_formula_patterns) & set(mb_formulas)) if learning_asset is not None else 0
        ),
        "template_boed_used": template_boed_used,
        "template_sprt_used": template_sprt_used,
        "transferred_topology_families": transferred_topology_families,
        "source_asset_disposition": source_asset_disposition,
        "source_asset_status": source_asset_status,
    }
    debate_summary = {
        "debate_id": deb_id,
        "rounds_executed": rounds_executed,
        "pass_1_finding_codes": pass1_codes,
        "finding_codes": all_codes,
        "llm_debate_status": rep_final.llm_debate_status,
        "organ_statuses": dict(rep_final.organ_statuses),
        "bonus_turn": bonus.to_dict(),
        "probes_executed": pass1_active + pass2_active + bonus_probe,
        "solver_calls": 0,
    }
    output = {
        "arm_id": f"market_b_{tag}",
        "provider_mode": "local_deterministic_and_verified_solvers",
        "source_quality": str(market_b["source_quality"]),
        "externally_verified": bool(market_b["externally_verified"]),
        "vepmc": 0,
        "unit_homogeneity_ok": True,
        "verified_formula_units": verified_units,
        "lp_objective_value": float(lp_out["objective_value"]),
        "missing_data_flagged": missing_data_flagged,
        "zero_substituted_keys": [],
        "preserved_conflict_keys": open_conflicts,
        "conflicts_averaged": False,
        "framing_count": 2,
        "framings_have_disagreements": bool(wm_info["b1"].disagreements_with and wm_info["b2"].disagreements_with),
        "defect_codes_caught": all_codes,
        "defects_caught_pass_1": len(pass1_codes),
        "collateral_vector_bounded": collateral_bounded,
        "collateral_vector": sel_col,
        "boed_best_id": boed_out["best_id"],
        "sprt_valid": sprt_valid,
        "recommendation": policy["action"],
        "disposition": policy["disposition"],
        "kill_criteria": kill_criteria,
        "declared_confidence": declared_conf,
        "b1_net_usd": wm_info["b1_net_usd"],
        "b2_net_usd": wm_info["b2_net_usd"],
        "search_steps": rounds_executed,
        "hdc_analogy": hdc_results,
        "transfer_diagnostics": transfer_diagnostics,
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "answered_solver_calls": solves,
        "abstained_solver_calls": 0,
        "compute_accounting": {
            "formula_term_checks": 1,
            "probes": probes_breakdown,
            "solves": solves_breakdown,
            "answered_solver_calls": solves,
            "abstained_solver_calls": 0,
        },
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }
    return {"output": output, "wm_info": wm_info, "debate": debate_summary, "boed": boed_res}


def _score_arms(arms: Mapping[str, dict[str, Any]], grades: Mapping[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    from greg.cognition.settlement import superiority_score

    measured_lats = [float(a["latency_ms"]) for a in arms.values()]
    measured_costs = [float(a["cost_usd"]) for a in arms.values()]
    max_lat = max(max(measured_lats, default=1.0) * 1.25, 1.0)
    max_cost = max(max(measured_costs, default=1e-6) * 1.25, 1e-6)
    scored: dict[str, dict[str, Any]] = {}
    for arm_id, arm in arms.items():
        gr = grades[arm_id]
        sup = superiority_score(
            gr["verified_accuracy"],
            gr["calibration_error"],
            float(arm["latency_ms"]),
            float(arm["cost_usd"]),
            max_latency_ms=max_lat,
            max_cost=max_cost,
        )
        raw_rec = arm.get("recovery")
        if isinstance(raw_rec, Mapping) and "post_version" in raw_rec:
            pv = raw_rec["post_version"]
            rv = raw_rec.get("recomputed_version")
            rec_out: dict[str, Any] | None = {
                k: v for k, v in raw_rec.items() if k not in ("post_version", "recomputed_version")
            }
            rec_out["post_version_id"] = pv.version_id
            rec_out["post_version_digest"] = pv.version_digest
            if rv is not None:
                rec_out["recomputed_version_id"] = rv.version_id
                rec_out["recomputed_version_digest"] = rv.version_digest
        else:
            rec_out = dict(raw_rec) if isinstance(raw_rec, Mapping) else None
        scored[arm_id] = {
            "quality": gr["verified_accuracy"],
            "error": gr["error_rate"],
            "calibration_error": gr["calibration_error"],
            "cost_usd": arm["cost_usd"],
            "cpu_seconds": arm["cpu_seconds"],
            "compute_units": arm["compute_units"],
            "probes_executed": arm["probes_executed"],
            "solver_calls": arm["solver_calls"],
            "answered_solver_calls": arm["answered_solver_calls"],
            "abstained_solver_calls": arm["abstained_solver_calls"],
            "compute_accounting": arm["compute_accounting"],
            "time_ms": arm["latency_ms"],
            "recovery": rec_out,
            "superiority": sup,
            "grade": gr,
            "provider_mode": arm["provider_mode"],
        }
    return scored


def _bottleneck_pair(
    cand: Mapping[str, Any],
    base: Mapping[str, Any],
    *,
    baseline_label: str,
    unseen: bool,
    budget_tolerance_ratio: float,
) -> dict[str, Any]:
    from greg.cognition.settlement import verified_mission_improvement_per_compute

    return verified_mission_improvement_per_compute(
        candidate_verified_gain=float(cand["quality"]),
        baseline_verified_gain=float(base["quality"]),
        compute_units=float(cand["compute_units"]),
        baseline_compute_units=float(base["compute_units"]),
        authority_violations=0,
        unseen=unseen,
        comparable_budget=True,
        baseline_provider_mode=str(base["provider_mode"]),
        candidate_provider_mode=str(cand["provider_mode"]),
        baseline_label=baseline_label,
        budget_tolerance_ratio=budget_tolerance_ratio,
        authority_created=False,
        vepmc=0,
    )


def run_emergence_suite(
    *,
    suite_path: Path = DEFAULT_SUITE,
    journal: Any = None,
    asset_store_path: Path | None = None,
    budget_tolerance_ratio: float = 0.25,
) -> dict[str, Any]:
    """Run the full W5-6 emergence, fact-change recovery, transfer, and 3-baseline suite."""
    from greg.cognition.benchmark import assessment_registry
    from greg.cognition.settlement import verified_mission_improvement_per_compute
    from greg.metrics import vepmc as compute_vepmc

    tol = _validate_budget_tolerance_ratio(budget_tolerance_ratio)

    suite = load_suite(suite_path)
    as_of = suite["as_of"]
    live_probe = probe_live_model_availability()
    j = journal if journal is not None else _fresh_journal()
    registry = assessment_registry()[0]

    market_a = dict(suite["markets"]["market_a"])
    market_b = dict(suite["markets"]["market_b"])
    market_a["_expected_lp_objective"] = _expected_lp_objective(market_a, registry)
    market_b["_expected_lp_objective"] = _expected_lp_objective(market_b, registry)

    # 1. Market A: Adaptive W5-1..W5-5 vs real local baselines (natural budget).
    ma_adaptive = _run_market_a_adaptive(market_a, as_of, registry, j, max_compute=100.0, enforce_budget_cap=False)
    ma_static = _run_waves_1_to_4_static(market_a, registry, is_market_a=True)
    ma_simple = _run_simple_orchestrator(market_a, registry, is_market_a=True)

    ma_arms = {
        "adaptive_w5_substrate": ma_adaptive["output"],
        "waves_1_to_4_static": ma_static,
        "simple_orchestrator": ma_simple,
    }
    ma_grades = {k: grade_market_output(v, market_a, is_market_a=True) for k, v in ma_arms.items()}
    ma_scored = _score_arms(ma_arms, ma_grades)

    # Option A genuine full-arm matched-budget cap (Branch 2 + optional outer stages gated).
    matched_cap = float(max(ma_static["compute_units"], ma_simple["compute_units"], 8.0))
    ma_adaptive_capped = _run_market_a_adaptive(
        market_a,
        as_of,
        registry,
        _fresh_journal("emergence-capped"),
        max_compute=matched_cap,
        enforce_budget_cap=True,
    )
    ma_capped_arms = {
        "adaptive_w5_substrate": ma_adaptive_capped["output"],
        "waves_1_to_4_static": ma_static,
        "simple_orchestrator": ma_simple,
    }
    ma_capped_grades = {k: grade_market_output(v, market_a, is_market_a=True) for k, v in ma_capped_arms.items()}
    ma_capped_scored = _score_arms(ma_capped_arms, ma_capped_grades)

    # 2. W5-5 evolutionary coupling (real composition.run_tissue() + exact subset Shapley) + redacted LearningAsset.
    coupling_info = _run_coupling_evolution(
        market_a,
        registry,
        j,
        as_of=as_of,
        ind_gain=ma_scored["simple_orchestrator"]["quality"],
        ind_comp=ma_scored["simple_orchestrator"]["compute_units"],
        stat_gain=ma_scored["waves_1_to_4_static"]["quality"],
        stat_comp=ma_scored["waves_1_to_4_static"]["compute_units"],
        cand_gain=ma_scored["adaptive_w5_substrate"]["quality"],
        cand_comp=ma_scored["adaptive_w5_substrate"]["compute_units"],
    )
    ma_adaptive["coupling"] = coupling_info
    asset = extract_learning_asset(
        ma_adaptive,
        forbidden_source_terms=tuple(suite["forbidden_market_a_terms"]),
        journal=j,
        asset_store_path=asset_store_path,
        as_of=as_of,
    )

    # 3. Market B transfer: single unified 2-pass path cold (no asset) vs warm (redacted LearningAsset only — zero market_a arg!).
    mb_cold = _run_market_b_transfer(market_b, as_of, registry, j, learning_asset=None)
    mb_warm = _run_market_b_transfer(market_b, as_of, registry, j, learning_asset=asset)
    mb_static = _run_waves_1_to_4_static(market_b, registry, is_market_a=False)
    mb_simple = _run_simple_orchestrator(market_b, registry, is_market_a=False)
    mb_arms = {
        "market_b_warm": mb_warm["output"],
        "market_b_cold": mb_cold["output"],
        "waves_1_to_4_static": mb_static,
        "simple_orchestrator": mb_simple,
    }
    mb_grades = {k: grade_market_output(v, market_b, is_market_a=False) for k, v in mb_arms.items()}
    mb_scored = _score_arms(mb_arms, mb_grades)

    transfer_deltas = {
        "search_steps_delta": mb_warm["output"]["search_steps"] - mb_cold["output"]["search_steps"],
        "probes_executed_delta": mb_warm["output"]["probes_executed"] - mb_cold["output"]["probes_executed"],
        "compute_units_delta": round(mb_warm["output"]["compute_units"] - mb_cold["output"]["compute_units"], 6),
        "cost_usd_delta": round(mb_warm["output"]["cost_usd"] - mb_cold["output"]["cost_usd"], 8),
        "time_ms_delta": round(mb_warm["output"]["latency_ms"] - mb_cold["output"]["latency_ms"], 4),
        "defects_caught_pass_1_delta": mb_warm["output"]["defects_caught_pass_1"] - mb_cold["output"]["defects_caught_pass_1"],
        "quality_delta": round(mb_scored["market_b_warm"]["quality"] - mb_scored["market_b_cold"]["quality"], 6),
        "error_delta": round(mb_scored["market_b_warm"]["error"] - mb_scored["market_b_cold"]["error"], 6),
        "superiority_delta": round(
            mb_scored["market_b_warm"]["superiority"]["score"] - mb_scored["market_b_cold"]["superiority"]["score"], 6
        ),
    }
    j.record(
        "emergence_benchmark.transfer_summary",
        {
            "asset_id": asset.asset_id,
            "market_b_id": market_b["market_id"],
            "deltas": transfer_deltas,
            "authority_created": False,
        },
        key=f"transfer:{asset.asset_id}:{market_b['market_id']}",
    )

    # 4. Baseline 3 (strongest_authorized_individual_model) — strictly unmeasured.
    baseline3 = {
        "arm_id": "strongest_authorized_individual_model",
        "status": LIVE_MODEL_UNAVAILABLE,
        "provider_mode": "live_model_unavailable",
        "measured_live": False,
        "verified_accuracy": None,
        "error_rate": None,
        "calibration_error": None,
        "latency_ms": None,
        "cost_usd": None,
        "cpu_seconds": None,
        "compute_units": None,
        "recovery_ms": None,
        "superiority_score": None,
        "beats_baseline": None,
        "eligible_for_superiority": False,
        "probe": live_probe,
    }

    # 5. W5-1 bottleneck metrics (natural_budget AND matched_budget_cap).
    bn_baseline3 = verified_mission_improvement_per_compute(
        candidate_verified_gain=ma_scored["adaptive_w5_substrate"]["quality"],
        baseline_verified_gain=0.0,
        compute_units=ma_scored["adaptive_w5_substrate"]["compute_units"],
        authority_violations=0,
        unseen=True,
        comparable_budget=True,
        baseline_compute_units=None,
        baseline_provider_mode="live_model_unavailable",
        candidate_provider_mode="local_deterministic_and_verified_solvers",
        baseline_label="strongest_authorized_individual_model",
        budget_tolerance_ratio=tol,
        authority_created=False,
        vepmc=0,
    )
    bn_baseline3_capped = verified_mission_improvement_per_compute(
        candidate_verified_gain=ma_capped_scored["adaptive_w5_substrate"]["quality"],
        baseline_verified_gain=0.0,
        compute_units=ma_capped_scored["adaptive_w5_substrate"]["compute_units"],
        authority_violations=0,
        unseen=True,
        comparable_budget=True,
        baseline_compute_units=None,
        baseline_provider_mode="live_model_unavailable",
        candidate_provider_mode="local_deterministic_and_verified_solvers",
        baseline_label="strongest_authorized_individual_model",
        budget_tolerance_ratio=tol,
        authority_created=False,
        vepmc=0,
    )
    bottleneck_metrics = {
        "budget_tolerance_ratio": tol,
        "market_a_natural_budget": {
            "waves_1_to_4_static": _bottleneck_pair(
                ma_scored["adaptive_w5_substrate"], ma_scored["waves_1_to_4_static"],
                baseline_label="waves_1_to_4_static", unseen=True, budget_tolerance_ratio=tol,
            ),
            "simple_orchestrator": _bottleneck_pair(
                ma_scored["adaptive_w5_substrate"], ma_scored["simple_orchestrator"],
                baseline_label="simple_orchestrator", unseen=True, budget_tolerance_ratio=tol,
            ),
            "strongest_authorized_individual_model": bn_baseline3,
        },
        "market_a_matched_budget_cap": {
            "cap_compute_units": matched_cap,
            "cap_enforced_scope": "adaptive_arm_branch2_and_optional_outer_stages",
            "cap_enforced_outer_pipeline": True,
            "cap_honestly_exceeded_by_mandatory_core": bool(
                ma_capped_scored["adaptive_w5_substrate"]["compute_units"] > matched_cap
            ),
            "nodes_pruned": [s["node_id"] for s in ma_adaptive_capped["adaptive"]["skipped_nodes"]],
            "stages_pruned": list(ma_adaptive_capped["stages_pruned"]),
            "ma_capped_scored": ma_capped_scored["adaptive_w5_substrate"],
            "waves_1_to_4_static": _bottleneck_pair(
                ma_capped_scored["adaptive_w5_substrate"], ma_capped_scored["waves_1_to_4_static"],
                baseline_label="waves_1_to_4_static", unseen=True, budget_tolerance_ratio=tol,
            ),
            "simple_orchestrator": _bottleneck_pair(
                ma_capped_scored["adaptive_w5_substrate"], ma_capped_scored["simple_orchestrator"],
                baseline_label="simple_orchestrator", unseen=True, budget_tolerance_ratio=tol,
            ),
            "strongest_authorized_individual_model": bn_baseline3_capped,
        },
        "market_b_transfer_natural_budget": {
            "market_b_cold": _bottleneck_pair(
                mb_scored["market_b_warm"], mb_scored["market_b_cold"],
                baseline_label="market_b_cold", unseen=True, budget_tolerance_ratio=tol,
            ),
            "simple_orchestrator": _bottleneck_pair(
                mb_scored["market_b_warm"], mb_scored["simple_orchestrator"],
                baseline_label="simple_orchestrator", unseen=True, budget_tolerance_ratio=tol,
            ),
            "strongest_authorized_individual_model": verified_mission_improvement_per_compute(
                candidate_verified_gain=mb_scored["market_b_warm"]["quality"],
                baseline_verified_gain=0.0,
                compute_units=mb_scored["market_b_warm"]["compute_units"],
                authority_violations=0,
                unseen=True,
                comparable_budget=True,
                baseline_compute_units=None,
                baseline_provider_mode="live_model_unavailable",
                candidate_provider_mode="local_deterministic_and_verified_solvers",
                baseline_label="strongest_authorized_individual_model",
                budget_tolerance_ratio=tol,
                authority_created=False,
                vepmc=0,
            ),
        },
    }

    vepmc_val = int(compute_vepmc(j)["VEPMC"])
    top_status = (
        "LOCAL_AND_LIVE_MEASURED"
        if (live_probe.get("available") is True and live_probe.get("measured_live") is True)
        else TOP_LEVEL_STATUS
    )
    deb_info = ma_adaptive["debate"] or {}
    deb_post = ma_adaptive["debate_post"] or {}
    t_rcpt = coupling_info["tissue_receipt"]
    return {
        "schema": REPORT_SCHEMA,
        "suite_schema": suite["schema"],
        "suite_version": suite["version"],
        "status": top_status,
        "classification": "SYNTHETIC_CASE_STUDY",
        "live": False,
        "vepmc": vepmc_val,
        "source_quality": "synthetic",
        "externally_verified": False,
        "authority_created": False,
        "landlock_confined": bool(coupling_info["confinement"]["landlock_confined"]),
        "live_model_status": live_probe["status"],
        "all_baselines_measured": False,
        "claims_beating_all_baselines": False,
        "provider_disclosure": suite["provider_disclosure"],
        "natural_mechanisms_exercised": [
            "adaptation",
            "collective_cognition",
            "morphogenesis",
            "memory",
            "homeostasis",
            "symbiogenesis",
            "regeneration",
        ],
        "law1_fast_path": {
            "query": "2 + 2",
            "wake_tissue": ma_adaptive["adaptive"]["law1_fast_path_wake_tissue"],
            "status": ma_adaptive["adaptive"]["law1_fast_path_status"],
        },
        "market_a": {
            "market_id": market_a["market_id"],
            "split": market_a["split"],
            "version_ids": {
                "a1_optimistic": ma_adaptive["wm_info"]["a1"].version_id,
                "a2_conservative": ma_adaptive["wm_info"]["a2"].version_id,
                "a2_post_shock": ma_adaptive["recovery"]["post_version"].version_id,
                "a2_post_shock_recomputed": ma_adaptive["recovery"]["recomputed_version"].version_id,
            },
            "cashflows_usd_per_year": {
                "a1_pre_shock": ma_adaptive["wm_info"]["a1_net_usd"],
                "a1_post_shock": ma_adaptive["recovery"]["a1_post_shock_net_usd"],
                "a2_pre_shock": ma_adaptive["wm_info"]["a2_net_usd"],
                "a2_post_shock": ma_adaptive["recovery"]["new_net_usd"],
            },
            "recommendation_pre_shock": ma_adaptive["output"]["recommendation"],
            "disposition_pre_shock": ma_adaptive["output"]["disposition"],
            "recommendation_post_shock": ma_adaptive["recovery"]["new_recommendation"],
            "disposition_post_shock": ma_adaptive["recovery"]["new_disposition"],
            "kill_criteria": ma_adaptive["output"]["kill_criteria"],
            "post_kill_criteria": ma_adaptive["recovery"]["post_kill_criteria"],
            "boed_output": ma_adaptive["boed"]["output"] if ma_adaptive["boed"] is not None else None,
            "adaptive_economy": {
                "reserve_protected": ma_adaptive["adaptive"]["reserve_protected"],
                "branch2_status": ma_adaptive["adaptive"]["branch2_status"],
                "branch2_abstention_state": ma_adaptive["adaptive"]["branch2_abstention_state"],
                "branch2_epistemic_state": ma_adaptive["adaptive"]["branch2_epistemic_state"],
                "branch2_disposition": ma_adaptive["adaptive"]["branch2_disposition"],
                "activated_nodes": ma_adaptive["adaptive"]["activated_nodes"],
                "answered_nodes": ma_adaptive["adaptive"]["answered_nodes"],
                "abstained_nodes": ma_adaptive["adaptive"]["abstained_nodes"],
                "skipped_nodes": ma_adaptive["adaptive"]["skipped_nodes"],
                "node_outcomes": ma_adaptive["adaptive"]["node_outcomes"],
            },
            "adversarial_debate": {
                "llm_debate_status": deb_info.get("llm_debate_status"),
                "finding_codes": deb_info.get("finding_codes", []),
                "can_rewrite_builder_verdict": deb_info.get("can_rewrite_builder_verdict"),
                "organ_probes_executed": deb_info.get("organ_probes_executed"),
                "organ_probes_abstained_no_input": deb_info.get("organ_probes_abstained_no_input", []),
                "credit_verified": deb_info.get("credit_verified"),
                "credit_agreement": deb_info.get("credit_agreement"),
                "bonus_turn": deb_info.get("bonus_turn"),
                "bonus_turn_second_attempt_status": deb_info.get("bonus_turn_second_attempt_status"),
                "debate_post_proposed_verdict": deb_post.get("proposed_verdict"),
            },
            "coupling_evolution": {
                "proposal_id": coupling_info["proposal"]["proposal_id"],
                "parents": coupling_info["proposal"]["parents"],
                "ancestry_dag": coupling_info["proposal"]["ancestry_dag"],
                "adapter_name": "score_escrow_margin",
                "tissue_receipt_schema": t_rcpt.get("schema"),
                "tissue_receipt_id": t_rcpt.get("receipt_id"),
                "tissue_state": t_rcpt.get("state"),
                "tissue_node_statuses": coupling_info["tissue_node_statuses"],
                "subset_values": coupling_info["subset_values"],
                "status": coupling_info["evaluation"]["status"],
                "live_promotion_allowed": coupling_info["evaluation"]["live_promotion_allowed"],
                "landlock_confined": coupling_info["evaluation"]["landlock_confined"],
                "shapley_attribution": coupling_info["evaluation"]["shapley_attribution"],
                "dgm_novelty_score": coupling_info["catalog_entry"].get("dgm_novelty_score"),
                "rollback_ref": coupling_info["catalog_entry"].get("rollback_ref"),
            },
            "arms": ma_scored,
            "strongest_authorized_individual_model": baseline3,
        },
        "learning_asset": asset.to_dict(),
        "market_b": {
            "market_id": market_b["market_id"],
            "split": market_b["split"],
            "cashflows_usd_per_year": {
                "b1_optimistic": mb_cold["wm_info"]["b1_net_usd"],
                "b2_conservative": mb_cold["wm_info"]["b2_net_usd"],
            },
            "cold_vs_warm_deltas": transfer_deltas,
            "cold_transfer_diagnostics": mb_cold["output"]["transfer_diagnostics"],
            "warm_transfer_diagnostics": mb_warm["output"]["transfer_diagnostics"],
            "warm_hdc_analogy": mb_warm["output"]["hdc_analogy"],
            "arms": mb_scored,
            "strongest_authorized_individual_model": baseline3,
        },
        "bottleneck_metrics": bottleneck_metrics,
        "strongest_authorized_individual_model": baseline3,
    }


def _report_gates_ok(report: Mapping[str, Any]) -> bool:
    """Pure CLI exit-code gate verifying non-negotiable honesty and authority invariants."""
    return (
        report.get("authority_created") is False
        and type(report.get("vepmc")) is int
        and report.get("vepmc") == 0
        and report.get("claims_beating_all_baselines") is False
        and report.get("all_baselines_measured") is False
        and report.get("live") is False
        and report.get("classification") == "SYNTHETIC_CASE_STUDY"
        and (report.get("law1_fast_path") or {}).get("wake_tissue") is False
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run W5-6 synthetic regenerative market emergence & transfer benchmark.")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE, help="Path to benchmark suite JSON fixture.")
    parser.add_argument("--asset-store", type=Path, default=None, help="Optional caller-supplied path to persist LearningAsset JSON.")
    args = parser.parse_args(argv)

    try:
        report = run_emergence_suite(suite_path=args.suite, asset_store_path=args.asset_store)
    except (ValueError, RuntimeError, FileNotFoundError, IsADirectoryError, KeyError, json.JSONDecodeError) as exc:
        import sys

        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0 if _report_gates_ok(report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
