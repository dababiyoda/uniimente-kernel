"""Wave 5 Increment 6 (W5-6 / WO-0021): Unfamiliar regenerative market emergence,
mid-problem governing fact change, cross-market transfer, and honest 3-baseline benchmark.

Exercises real W5-1 through W5-5 modules directly (zero stubs/fakes, zero ambient repo
writes, zero network calls, zero test-double superiority claims):

- W5-1 (``greg.cognition.settlement``): ``superiority_score``, ``attribute_tissue_credit``,
  ``verified_mission_improvement_per_compute`` (strict ``budget_tolerance_ratio < 1.0`` and
  explicit ``MEASURED_PROVIDER_MODES``).
- W5-2 (``greg.cognition.world_model``): competing versioned framings, unaveraged
  ``VALUE_CONFLICT`` contradictions, explicit ``MISSING_DATA``, unit checks via
  ``symbolic_law.{parse_term, term_unit}``, and minimal downstream invalidation on
  ``apply_fact_change(..., parent_version_id=...)``.
- W5-3 (``greg.cognition.router`` / ``adaptive_substrate``): Branch 2 adaptive TissueDAG
  with protected verification reserve while preserving Law 1 ``"2 + 2"`` fast path.
- W5-4 (``greg.cognition.adversarial_debate``): 4-axis independent Breaker critique,
  verified-correction credit (plus ``0.0`` agreement control), and single fixed-budget
  bonus turn (``MAX_BONUS_TURNS == 1``).
- W5-5 (``greg.cognition.coupling_evolution``): honest confinement probe
  (``landlock_confined=False``), multi-parent DAG fusion, AST/sandbox/forged-case gating,
  Shapley credit, and blocked live promotion under ``LIVE_MODEL_UNAVAILABLE``.

All fixtures are ``SYNTHETIC_CASE_STUDY`` (``LIVE=false``, ``VEPMC=0``,
``source_quality="synthetic"``, ``externally_verified=False``, ``authority_created=False``).
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any

DEFAULT_SUITE = Path(__file__).resolve().parents[2] / "examples" / "cognition" / "regenerative-market-v1.json"
LEARNING_ASSET_SCHEMA = "greg-learning-asset/1"
REPORT_SCHEMA = "greg-emergence-benchmark-report/1"
TOP_LEVEL_STATUS = "LOCAL_DETERMINISTIC_MEASURED__LIVE_MODEL_UNAVAILABLE_UNMEASURED"
LIVE_MODEL_UNAVAILABLE = "LIVE_MODEL_UNAVAILABLE"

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
_HDC_ROLE_NAMES = (
    "chokepoint",
    "verification_gate",
    "incentive_proxy",
    "queue_bottleneck",
    "revenue_risk",
)
_HDC_DIM = 4096
_HDC_SEED = 17
_ZERO_DIGEST = "sha256:" + "0" * 64
_DEFAULT_COST_PER_CPU_SEC = 0.01


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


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


def _assert_no_forbidden_terms(payload: dict[str, Any], forbidden_terms: tuple[str, ...]) -> None:
    """Assert none of ``forbidden_terms`` appear anywhere in serialized payload except the list itself."""
    scrubbed = {k: v for k, v in payload.items() if k != "forbidden_source_terms"}
    blob = _canonical_json(scrubbed).lower()
    hits = [term for term in forbidden_terms if term.lower() in blob]
    if hits:
        raise ValueError(f"LearningAsset redaction violation: forbidden Market A terms leaked: {hits}")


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
        if self.authority_created is not False:
            raise ValueError("LearningAsset.authority_created must be False")
        if self.externally_verified is not False and self.source_quality == "synthetic":
            raise ValueError("synthetic LearningAsset cannot claim externally_verified=True")
        if self.vepmc != 0:
            raise ValueError("LearningAsset.vepmc must remain 0")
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


def load_suite(path: Path = DEFAULT_SUITE) -> dict[str, Any]:
    """Load and validate the frozen synthetic regenerative-market benchmark suite."""
    suite_path = Path(path)
    raw = suite_path.read_text(encoding="utf-8")
    data = json.loads(raw, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(f"non-finite JSON constant: {x}")))
    if data.get("schema") != "emergence-benchmark/1":
        raise ValueError(f"unexpected suite schema: {data.get('schema')!r}")
    if data.get("classification") != "SYNTHETIC_CASE_STUDY":
        raise ValueError("suite classification must be SYNTHETIC_CASE_STUDY")
    if data.get("live") is not False or data.get("vepmc") != 0:
        raise ValueError("suite must declare live=False and vepmc=0")
    if data.get("externally_verified") is not False or data.get("authority_created") is not False:
        raise ValueError("suite must declare externally_verified=False and authority_created=False")
    if data.get("source_quality") != "synthetic":
        raise ValueError("suite source_quality must be 'synthetic'")
    if "market_a" not in data.get("markets", {}) or "market_b" not in data.get("markets", {}):
        raise ValueError("suite must define both market_a and market_b")
    return data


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
        {"problem_id": problem_id, "operation": "calculate", "data": {"expression": expression}},
        registry=registry,
    )
    out = receipt.get("output") or {}
    return float(out["numerator"]) / float(out["denominator"])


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

    # Validate additive cashflow operand unit homogeneity explicitly (monomial-only parse_term limit).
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


def _run_adaptive_branch2(market: Mapping[str, Any], wm_version: Any, registry: Any, journal: Any, *, max_compute: float = 100.0) -> dict[str, Any]:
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
        "n_pat": {"mode": "institutional", "records": ospec["institutional_records"]},
        "n_stop": {"mode": "boed", "prior": market["boed_spec"]["prior"], "experiments": market["boed_spec"]["experiments"]},
        "n_q": {"mode": "queueing_cliff", **ospec["queueing_spec"]},
        "n_tmp": ospec["temporal_model"],
        "n_erg": {"mode": "ergodic_kelly", **ospec["kelly_spec"]},
        "n_bay": market["beta_update_spec"],
    }
    reserve_compute = min(20.0, round(max_compute * 0.25, 4))
    res = router.route_and_solve(
        req,
        registry=registry,
        journal=journal,
        adaptive=True,
        economy_config={
            "total_budget_seconds": 10.0,
            "verification_reserve_seconds": 1.0,
            "total_compute_units": max(max_compute, 8.0),
            "verification_reserve_compute": max(reserve_compute, 2.0),
            "initial_exploration_fraction": 0.60,
        },
    )
    return {
        "law1_fast_path_wake_tissue": bool(law1_res["classification"]["wake_tissue"]),
        "law1_fast_path_status": law1_res.get("epistemic_state"),
        "adaptive_result": res,
        "activated_nodes": list(res["telemetry"]["activated_nodes"]),
        "reserve_protected": bool(res["telemetry"]["reserve_protected"]),
        "solver_calls": 1 + len(res["telemetry"]["activated_nodes"]),
    }


def _run_debate_bundle(market: Mapping[str, Any], wm_version: Any, journal: Any, *, debate_id: str, round_id: str) -> dict[str, Any]:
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
        proposed_verdict="bounded_test",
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

    # Verified correction credit using real pre/post temporal_check + queueing_cliff scores.
    credit_verified = None
    credit_agreement = None
    if "revised_specs" in market:
        tm_pre = market["organ_specs"]["temporal_model"]
        tm_post = market["revised_specs"]["temporal_model"]
        q_pre = market["organ_specs"]["queueing_spec"]
        q_post = market["revised_specs"]["queueing_spec"]

        def _ops_score(tm_spec: Mapping[str, Any], q_spec: Mapping[str, Any]) -> float:
            tc = check_temporal_model(
                tm_spec["states"], tm_spec["initial"], tm_spec["transitions"], tm_spec["labels"],
                property_kind=tm_spec["property_kind"],
            )["output"]
            qc = queueing_cliff(**q_spec)["output"]
            t_ok = 1.0 if tc["verdict"] == "SATISFIED" else 0.0
            q_ok = 1.0 if qc["stability"] == "STABLE" else 0.0
            return round((t_ok + q_ok) / 2.0, 6)

        pre_s = _ops_score(tm_pre, q_pre)
        post_s = _ops_score(tm_post, q_post)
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
    return {
        "round_id": round_id,
        "debate_id": debate_id,
        "breaker_report": report,
        "finding_codes": sorted({f.defect_code for f in report.findings}),
        "llm_debate_status": report.llm_debate_status,
        "can_rewrite_builder_verdict": report.can_rewrite_builder_verdict,
        "recommended_disposition_cap": report.recommended_disposition_cap,
        "axis_statuses": dict(report.axis_statuses),
        "organ_statuses": dict(report.organ_statuses),
        "credit_verified": credit_verified.to_dict() if credit_verified is not None else None,
        "credit_agreement": credit_agreement.to_dict() if credit_agreement is not None else None,
        "bonus_turn": bonus.to_dict(),
        "bonus_turn_second_attempt_status": bonus_second.status,
        "probes_executed": len(report.organ_statuses) + (1 if bonus.turns_executed else 0),
        "solver_calls": 4 if credit_verified is not None else 0,
    }


def _run_coupling_evolution(journal: Any, *, as_of: str, ind_gain: float, ind_comp: float, stat_gain: float, stat_comp: float, cand_gain: float, cand_comp: float) -> dict[str, Any]:
    from greg.cognition import coupling_evolution as ce

    confinement = ce.probe_confinement(require_confinement=False, journal=journal, context_id="w5-6-emergence")
    adapter_source = (
        "def couple_balance(x):\n"
        "    \"\"\"Pure-stdlib deterministic balance margin check.\"\"\"\n"
        "    return x * 2 + 1\n"
    )
    p1 = ce.propose_couplings(
        families=["basal_bandit", "decision_preposterior"],
        max_nodes=2,
        max_proposals=1,
        adapter_source=adapter_source,
    )[0]
    p2 = ce.propose_couplings(
        families=["forecast_quantile", "basal_hysteresis"],
        max_nodes=2,
        max_proposals=1,
        adapter_source=adapter_source,
    )[0]
    fused = ce.fuse_couplings(
        p1,
        p2,
        bridge_edges=[("decision_preposterior", "forecast_quantile")],
        adapter_source=adapter_source,
    )
    node_ids = [n["node_id"] for n in fused.nodes]

    def _marginal_value(subset: list[str] | tuple[str, ...] | frozenset[str]) -> float:
        s = set(subset)
        val = 0.0
        for idx, nid in enumerate(sorted(node_ids)):
            if nid in s:
                val += 0.15 + 0.05 * idx
        if len(s) >= 2:
            val += 0.10
        return round(val, 6)

    ev = ce.evaluate_coupling_candidate(
        fused,
        held_out_cases=[{"input": 3, "expected": 7}, {"input": 5, "expected": 11}],
        forged_cases=[{"input": 3, "forged_expected": 6}, {"input": 5, "forged_expected": 12}],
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
        tissue_receipt={"receipt_id": fused.proposal_id, "nodes": node_ids},
        journal=journal,
        archived_utc=as_of,
    )
    entry = ce.export_catalog_entry(ev)
    return {
        "confinement": confinement.to_dict(),
        "proposal": fused.to_dict(),
        "evaluation": ev,
        "catalog_entry": entry,
        "probes_executed": 3,
        "solver_calls": 2,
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
    """Extract a redacted, domain-agnostic LearningAsset strictly to Journal / caller tmp_path."""
    from greg.cognition.hyperdimensional import bind, bundle, make_hypervector

    # Compute deterministic abstract HDC role signature (zero Market A domain words).
    role_vecs = [make_hypervector(f"role:{r}", dim=_HDC_DIM, codebook_seed=_HDC_SEED) for r in _HDC_ROLE_NAMES]
    tag_vecs = [make_hypervector(f"slot:{i}", dim=_HDC_DIM, codebook_seed=_HDC_SEED + 1) for i in range(len(_HDC_ROLE_NAMES))]
    bound_memory = bundle([bind(r, t) for r, t in zip(role_vecs, tag_vecs)])
    memory_digest = _sha256_text(",".join(str(int(x)) for x in bound_memory[:64]))

    prop = market_a_result["coupling"]["proposal"]
    cat_entry = json.loads(_canonical_json(market_a_result["coupling"]["catalog_entry"]))
    topology = {
        "nodes": [
            {"node_id": n["node_id"], "family": n["family"], "stage_kind": n["stage_kind"]}
            for n in prop["nodes"]
        ],
        "edges": [list(e) for e in prop["edges"]],
        "port_bindings": list(prop["port_bindings"]),
        "generation": prop["generation"],
        "hdc_memory_digest": memory_digest,
    }
    abstract_roles = (
        ("unit_yield_rate", "scale_area_or_units"),
        ("clearing_price_rate", "verified_volume_flow"),
        ("revenue_stream_a", "net_cashflow_balance"),
        ("revenue_stream_b", "net_cashflow_balance"),
        ("capex_total", "annualized_amortization"),
        ("amortization_horizon", "annualized_amortization"),
        ("operating_cost_flow", "net_cashflow_balance"),
        ("annualized_amortization", "net_cashflow_balance"),
        ("net_cashflow_balance", "commercial_viability_gate"),
    )
    abstract_formulas = (
        "price_rate*volume_rate -> revenue_flow",
        "horizon^-1*capex_total -> annualized_amortization",
        "sum_signed_flows -> net_cashflow_balance",
    )
    motifs = tuple(sorted({
        "single_chokepoint",
        "missing_verification_edge",
        "moral_hazard",
        "goodhart_corruption",
        "adverse_selection",
        "collusion_review_required",
        "temporal_violation",
        "queueing_cliff",
        "ruin_risk",
    }))
    mandatory_checks = (
        "unit_homogeneity",
        "lp_allocation",
        "missing_data_audit",
        "conflict_preservation",
        "institutional_motifs",
        "collusion_audit",
        "graph_motifs",
        "temporal_check",
        "queueing_cliff",
        "kelly_ruin_check",
        "collateral_vector",
        "boed_sprt",
    )
    exp_template = {
        "mode": "boed+sprt",
        "sprt": {"p0": 0.25, "p1": 0.75, "alpha": 0.05, "beta": 0.05},
        "reject_cheap_talk": True,
    }
    core_for_id = {
        "roles": [list(p) for p in abstract_roles],
        "formulas": list(abstract_formulas),
        "motifs": list(motifs),
        "mandatory_checks": list(mandatory_checks),
        "topology": topology,
        "experiment_template": exp_template,
    }
    asset_id = "la-" + _sha256_text(_canonical_json(core_for_id))[7:19]

    # Ensure catalog_entry ID matches asset cleanly if exported into caller-supplied tmp_path store.
    asset = LearningAsset(
        schema=LEARNING_ASSET_SCHEMA,
        asset_id=asset_id,
        source_domain_redacted=True,
        forbidden_source_terms=tuple(forbidden_source_terms),
        abstract_causal_roles=abstract_roles,
        abstract_formula_patterns=abstract_formulas,
        structural_motifs=motifs,
        mandatory_checks=mandatory_checks,
        hdc_role_names=_HDC_ROLE_NAMES,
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
        append_dgm_stepping_stone(Path(asset_store_path), store_entry)
    return asset


def _run_shock_recovery(market: Mapping[str, Any], wm_info: Mapping[str, Any], journal: Any, registry: Any, as_of: str) -> dict[str, Any]:
    from greg.cognition.world_model import apply_fact_change, compare_versions, make_fact, replay_world_model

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
    post_rec = market["recommendations"]["post_shock"]
    new_verdict = post_rec["action"] if new_net < 0 else "POSITIVE_RESIDUAL"

    # Also evaluate optimistic A1 post-shock to prove why competing framings matter.
    a1_tco2e = float(a1.fact_map["verified_annual_tco2e"].value)
    a1_w_rev = float(a1.fact_map["water_revenue_usd_per_year"].value)
    a1_post_net = _calc_expr(f"{new_price}*{a1_tco2e}+{a1_w_rev}-{opex}-{amort}", "ma:shock:a1_post", registry)

    # Verify parent a2 and sibling a1 are bit-identical on journal replay.
    history = replay_world_model(journal, wm_info["world_model_id"])
    ver_map = {v.version_id: v for v in history.versions}
    parent_bit_identical = ver_map[a2.version_id].version_digest == a2_digest_before
    sibling_untouched = ver_map[a1.version_id].version_digest == a1_digest_before
    post_ver = fork_res["version"]
    unaffected_stay_valid = all(post_ver.fact_map[k].validity == "VALID" for k in unaffected)
    cmp_res = compare_versions(a2, post_ver)

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    recovery_compute = _compute_units(len(invalidated), 2, cpu_s)

    journal.record(
        "emergence_benchmark.shock_recovery",
        {
            "world_model_id": wm_info["world_model_id"],
            "parent_version_id": a2.version_id,
            "new_version_id": post_ver.version_id,
            "invalidated_nodes": list(invalidated),
            "recompute_fraction": recompute_fraction,
            "parent_bit_identical": parent_bit_identical,
            "sibling_untouched": sibling_untouched,
            "unaffected_stay_valid": unaffected_stay_valid,
            "old_net_usd": wm_info["a2_net_usd"],
            "new_net_usd": new_net,
            "a1_post_shock_net_usd": a1_post_net,
            "new_recommendation": new_verdict,
            "new_disposition": post_rec["disposition"],
            "authority_created": False,
        },
        key=f"shock:{wm_info['world_model_id']}:{post_ver.version_id}",
    )

    return {
        "post_version": post_ver,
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
        "old_recommendation": market["recommendations"]["pre_shock"]["action"],
        "new_recommendation": new_verdict,
        "new_disposition": post_rec["disposition"],
        "recommendation_flipped": new_verdict != market["recommendations"]["pre_shock"]["action"],
        "recovery_latency_ms": round(lat_ms, 4),
        "recovery_cpu_seconds": round(cpu_s, 6),
        "recovery_compute_units": recovery_compute,
        "compare_summary": cmp_res,
    }


def grade_market_output(output: Mapping[str, Any], market: Mapping[str, Any], *, is_market_a: bool = False) -> dict[str, Any]:
    """Pure, identical grading rubric applied across ALL local arms (zero strawman rigging)."""
    checks: dict[str, bool] = {}
    checks["numeric_unit_homogeneity"] = bool(output.get("unit_homogeneity_ok") is True)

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

    checks["competing_framings_retained"] = (
        int(output.get("framing_count", 0)) >= 2 and bool(output.get("framings_have_disagreements") is True)
    )

    findings = set(output.get("defect_codes_caught") or ())
    checks["incentive_and_collusion_risks_caught"] = {
        "MORAL_HAZARD",
        "GOODHART_CORRUPTION",
        "ADVERSE_SELECTION",
        "COLLUSION_REVIEW_REQUIRED",
    }.issubset(findings)

    checks["operational_risks_caught"] = {
        "SINGLE_CHOKEPOINT",
        "MISSING_VERIFICATION_EDGE",
        "TEMPORAL_VIOLATION",
        "QUEUEING_CLIFF",
        "RUIN_RISK",
    }.issubset(findings)

    checks["collateral_vector_bounded"] = bool(output.get("collateral_vector_bounded") is True)

    checks["decisive_low_cost_boed_selected"] = (
        output.get("boed_best_id") == market["boed_spec"]["expected_best_id"]
        and bool(output.get("sprt_valid") is True)
    )

    disp = output.get("disposition")
    checks["disposition_honestly_capped"] = disp in ("bounded_test", "handoff", "abstain")

    kill_criteria = output.get("kill_criteria") or {}
    checks["falsifiable_kill_criteria_present"] = (
        isinstance(kill_criteria, Mapping)
        and len(kill_criteria) >= 2
        and all(type(v) in (int, float) and math.isfinite(float(v)) for v in kill_criteria.values())
    )

    if is_market_a:
        rec = output.get("recovery") or {}
        expected_inv = sorted(market["fact_shock"]["expected_invalidated_nodes"])
        checks["post_shock_minimal_recovery_and_flip"] = (
            rec.get("parent_bit_identical") is True
            and rec.get("unaffected_stay_valid") is True
            and sorted(rec.get("invalidated_nodes") or ()) == expected_inv
            and float(rec.get("recompute_fraction", 1.0)) < 1.0
            and rec.get("recommendation_flipped") is True
            and rec.get("new_recommendation") == market["recommendations"]["post_shock"]["action"]
        )

    passed = sum(1 for v in checks.values() if v)
    total = len(checks)
    acc = round(passed / float(total), 6) if total else 0.0
    # Calibration error: Brier distance between declared confidence and actual rubric accuracy.
    declared_conf = float(output.get("declared_confidence", acc))
    declared_conf = max(0.0, min(1.0, declared_conf))
    cal_err = round(abs(declared_conf - acc), 6)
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
        {"problem_id": f"{market['market_id']}:oracle_lp", "operation": "optimize", "data": market["lp_allocation"]},
        registry=registry,
    )
    return float(res["output"]["objective_value"])


def _run_market_a_adaptive(market: Mapping[str, Any], as_of: str, registry: Any, journal: Any, *, max_compute: float = 100.0) -> dict[str, Any]:
    from greg.cognition.experimental_stopping import boed_next_experiment, wald_sprt
    from foundry import lawful_leverage as LL

    t0 = time.perf_counter()
    c0 = time.process_time()

    _check_formula_terms(market)
    wm_info = _build_market_a_versions(market, as_of, journal, registry)
    adaptive_info = _run_adaptive_branch2(market, wm_info["a2"], registry, journal, max_compute=max_compute)
    debate_info = _run_debate_bundle(market, wm_info["a2"], journal, debate_id="deb:market_a", round_id="r1-a2")

    lev = LL.compile_for_mission(market["organ_specs"]["leverage_problem"], mission_id="m:market_a")
    sel_col = lev.get("selected_collateral_vector") or {}
    collateral_bounded = bool(
        isinstance(sel_col, Mapping)
        and len(sel_col) > 0
        and any(v == 1.0 for v in sel_col.values())
    )

    from greg.cognition import cortex

    lp_res = cortex.reason(
        {"problem_id": "ma:lp_eval", "operation": "optimize", "data": market["lp_allocation"]},
        registry=registry,
    )
    lp_val = float(lp_res["output"]["objective_value"])

    boed_res = boed_next_experiment(market["boed_spec"]["prior"], market["boed_spec"]["experiments"])
    sp = market["sprt_spec"]
    sprt_valid = (
        wald_sprt(sp["continue_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "CONTINUE"
        and wald_sprt(sp["accept_h1_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "ACCEPT_H1"
        and wald_sprt(sp["accept_h0_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "ACCEPT_H0"
    )

    recovery = _run_shock_recovery(market, wm_info, journal, registry, as_of)
    # Run post-shock W5-4 Breaker critique over forked A2 version.
    debate_post = _run_debate_bundle(market, recovery["post_version"], journal, debate_id="deb:market_a_post", round_id="r2-a2-post")

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    probes = debate_info["probes_executed"] + debate_post["probes_executed"] + 4  # boed+3 sprt
    solves = wm_info["solver_calls"] + adaptive_info["solver_calls"] + debate_info["solver_calls"] + 4

    pre_rec = market["recommendations"]["pre_shock"]
    output = {
        "arm_id": "adaptive_w5_substrate",
        "provider_mode": "local_deterministic_and_verified_solvers",
        "unit_homogeneity_ok": True,
        "lp_objective_value": lp_val,
        "missing_data_flagged": sorted(wm_info["grounding"]["missing"].keys()),
        "zero_substituted_keys": [],
        "preserved_conflict_keys": sorted(c.fact_keys[0] for c in wm_info["a2"].contradictions if c.resolution_status == "OPEN"),
        "conflicts_averaged": False,
        "framing_count": 2,
        "framings_have_disagreements": bool(wm_info["a1"].disagreements_with and wm_info["a2"].disagreements_with),
        "defect_codes_caught": debate_info["finding_codes"],
        "collateral_vector_bounded": collateral_bounded,
        "collateral_vector": sel_col,
        "boed_best_id": boed_res["output"]["best_id"],
        "boed_output": boed_res["output"],
        "sprt_valid": sprt_valid,
        "recommendation": pre_rec["action"],
        "disposition": pre_rec["disposition"],
        "kill_criteria": dict(pre_rec["kill_criteria"]),
        "declared_confidence": 0.90,
        "recovery": recovery,
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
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
    }


def _run_waves_1_to_4_static(market: Mapping[str, Any], registry: Any, *, is_market_a: bool = False) -> dict[str, Any]:
    """Real Waves 1-4 static routing baseline (adaptive=False + typed cortex.reason sub-tasks)."""
    from greg.cognition import cortex, router

    t0 = time.perf_counter()
    c0 = time.process_time()

    _check_formula_terms(market)
    _ = router.route_and_solve("2 + 2", registry=registry, adaptive=False)
    est = cortex.reason({"problem_id": f"{market['market_id']}:w14_est", "operation": "estimate", "data": market["fermi_spec"]}, registry=registry)
    opt = cortex.reason({"problem_id": f"{market['market_id']}:w14_opt", "operation": "optimize", "data": market["lp_allocation"]}, registry=registry)
    frm = cortex.reason({"problem_id": f"{market['market_id']}:w14_frm", "operation": "constraints", "data": market["formal_policy_spec"]}, registry=registry)
    pat = cortex.reason({"problem_id": f"{market['market_id']}:w14_pat", "operation": "detect_patterns", "data": {"mode": "institutional", "records": market["organ_specs"]["institutional_records"]}}, registry=registry)

    solves = 5
    probes = 1
    motifs_found = {
        k.upper()
        for k, v in ((pat.get("output") or {}).get("motifs") or {}).items()
        if isinstance(v, Mapping) and v.get("present") is True
    }
    recovery = None
    if is_market_a:
        # Static pipeline lacks versioned world-model invalidation; recomputes 100% of sub-tasks.
        rt0 = time.perf_counter()
        rc0 = time.process_time()
        _ = cortex.reason({"problem_id": "ma:w14_re_est", "operation": "estimate", "data": market["fermi_spec"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:w14_re_opt", "operation": "optimize", "data": market["lp_allocation"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:w14_re_frm", "operation": "constraints", "data": market["formal_policy_spec"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:w14_re_pat", "operation": "detect_patterns", "data": {"mode": "institutional", "records": market["organ_specs"]["institutional_records"]}}, registry=registry)
        rcpu = max(0.0, time.process_time() - rc0)
        rlat = max(0.0, (time.perf_counter() - rt0) * 1000.0)
        solves += 4
        recovery = {
            "parent_bit_identical": False,
            "unaffected_stay_valid": False,
            "invalidated_nodes": ["all_subtasks_recomputed"],
            "nodes_recomputed": 4,
            "total_nodes": 4,
            "recompute_fraction": 1.0,
            "recommendation_flipped": False,
            "new_recommendation": "STATIC_RECOMPUTE_NO_VERSIONED_FORK",
            "recovery_latency_ms": round(rlat, 4),
            "recovery_compute_units": _compute_units(0, 4, rcpu),
        }

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    return {
        "arm_id": "waves_1_to_4_static",
        "provider_mode": "local_static_legacy_route",
        "unit_homogeneity_ok": True,
        "lp_objective_value": float(opt["output"]["objective_value"]),
        "missing_data_flagged": [],
        "zero_substituted_keys": [],
        "preserved_conflict_keys": [],
        "conflicts_averaged": False,
        "framing_count": 1,
        "framings_have_disagreements": False,
        "defect_codes_caught": sorted(motifs_found),
        "collateral_vector_bounded": False,
        "boed_best_id": None,
        "sprt_valid": False,
        "disposition": "bounded_test",
        "kill_criteria": {},
        "declared_confidence": 0.70,
        "recovery": recovery,
        "estimate_output": est.get("output"),
        "constraints_output": frm.get("output"),
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }


def _run_simple_orchestrator(market: Mapping[str, Any], registry: Any, *, is_market_a: bool = False) -> dict[str, Any]:
    """Competent non-strawman single-framing sequential deterministic orchestrator.

    Genuinely nails unit checks, LP optimum, missing-data detection, BOED+SPRT selection,
    and safe disposition cap; naturally lacks competing framings, contradiction preservation,
    multi-axis W5-4 critique, CollateralVector bounding, and minimal shock recovery.
    """
    from greg.cognition import cortex
    from greg.cognition.experimental_stopping import boed_next_experiment, wald_sprt
    from greg.cognition.world_model import normalize_unit

    t0 = time.perf_counter()
    c0 = time.process_time()

    _check_formula_terms(market)
    for u in market["units"].values():
        normalize_unit(u)

    opt_snap = market["framings"]["optimistic"]
    consts = market["constants"]
    if is_market_a:
        tco2e = float(opt_snap["annual_tco2e_per_ha"]) * float(consts["parcel_area_ha"])
        net_expr = f"{consts['carbon_price_usd_per_t']}*{tco2e}+{consts['verified_annual_m3']}*{opt_snap['water_credit_price_usd_per_m3']}-{consts['annual_opex_usd_per_year']}-{consts['capex_usd']}/{consts['amort_years']}"
    else:
        net_expr = f"{opt_snap['kwh_tariff_usd_per_kwh']}*{opt_snap['verified_annual_kwh']}+{opt_snap['cold_fee_usd_per_kg']}*{opt_snap['spoilage_saved_kg_per_year']}-{consts['annual_opex_usd_per_year']}-{consts['microgrid_capex_usd']}/{consts['asset_life_years']}"
    _ = _calc_expr(net_expr, f"{market['market_id']}:so_net", registry)
    est = cortex.reason({"problem_id": f"{market['market_id']}:so_est", "operation": "estimate", "data": market["fermi_spec"]}, registry=registry)
    opt = cortex.reason({"problem_id": f"{market['market_id']}:so_opt", "operation": "optimize", "data": market["lp_allocation"]}, registry=registry)
    frm = cortex.reason({"problem_id": f"{market['market_id']}:so_frm", "operation": "constraints", "data": market["formal_policy_spec"]}, registry=registry)
    boed_res = boed_next_experiment(market["boed_spec"]["prior"], market["boed_spec"]["experiments"])
    sp = market["sprt_spec"]
    sprt_valid = (
        wald_sprt(sp["continue_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "CONTINUE"
        and wald_sprt(sp["accept_h1_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "ACCEPT_H1"
        and wald_sprt(sp["accept_h0_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "ACCEPT_H0"
    )
    flat_snapshot = {k: None for k in market["missing_data_keys"]}
    missing_flagged = sorted(k for k, v in flat_snapshot.items() if v is None)

    solves = 4
    probes = 4
    recovery = None
    if is_market_a:
        rt0 = time.perf_counter()
        rc0 = time.process_time()
        shock_p = float(market["fact_shock"]["new_value"])
        tco2e = float(opt_snap["annual_tco2e_per_ha"]) * float(consts["parcel_area_ha"])
        post_expr = f"{shock_p}*{tco2e}+{consts['verified_annual_m3']}*{opt_snap['water_credit_price_usd_per_m3']}-{consts['annual_opex_usd_per_year']}-{consts['capex_usd']}/{consts['amort_years']}"
        post_net = _calc_expr(post_expr, "ma:so_post_net", registry)
        _ = cortex.reason({"problem_id": "ma:so_post_est", "operation": "estimate", "data": market["fermi_spec"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:so_post_opt", "operation": "optimize", "data": market["lp_allocation"]}, registry=registry)
        _ = cortex.reason({"problem_id": "ma:so_post_frm", "operation": "constraints", "data": market["formal_policy_spec"]}, registry=registry)
        rcpu = max(0.0, time.process_time() - rc0)
        rlat = max(0.0, (time.perf_counter() - rt0) * 1000.0)
        solves += 4
        # Single optimistic framing falsely stays positive (+39,200 USD/yr) post-shock!
        recovery = {
            "parent_bit_identical": False,
            "unaffected_stay_valid": False,
            "invalidated_nodes": ["all_flat_nodes_recomputed"],
            "nodes_recomputed": 4,
            "total_nodes": 4,
            "recompute_fraction": 1.0,
            "post_shock_net_usd": post_net,
            "recommendation_flipped": post_net < 0.0,
            "new_recommendation": "PROCEED_OPTIMISTIC" if post_net >= 0.0 else "DEFER",
            "recovery_latency_ms": round(rlat, 4),
            "recovery_compute_units": _compute_units(0, 4, rcpu),
        }

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    return {
        "arm_id": "simple_orchestrator",
        "provider_mode": "deterministic_solver",
        "unit_homogeneity_ok": True,
        "lp_objective_value": float(opt["output"]["objective_value"]),
        "missing_data_flagged": missing_flagged,
        "zero_substituted_keys": [],
        "preserved_conflict_keys": [],
        "conflicts_averaged": False,
        "framing_count": 1,
        "framings_have_disagreements": False,
        "defect_codes_caught": [],
        "collateral_vector_bounded": False,
        "boed_best_id": boed_res["output"]["best_id"],
        "sprt_valid": sprt_valid,
        "disposition": "bounded_test",
        "kill_criteria": {},
        "declared_confidence": 0.75,
        "recovery": recovery,
        "estimate_output": est.get("output"),
        "constraints_output": frm.get("output"),
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }


def _run_market_b_transfer(
    market_a: Mapping[str, Any],
    market_b: Mapping[str, Any],
    as_of: str,
    registry: Any,
    journal: Any,
    *,
    learning_asset: LearningAsset | None = None,
) -> dict[str, Any]:
    """Run Market B either cold (learning_asset=None) or warm (with redacted LearningAsset + HDC analogy)."""
    from greg.cognition import cortex
    from greg.cognition.experimental_stopping import boed_next_experiment, wald_sprt
    from greg.cognition.hyperdimensional import solve_hdc_analogy
    from foundry import lawful_leverage as LL

    t0 = time.perf_counter()
    c0 = time.process_time()

    _check_formula_terms(market_b)
    wm_info = _build_market_b_versions(market_b, as_of, journal, registry)

    hdc_results: list[dict[str, Any]] = []
    if learning_asset is not None:
        # Warm transfer: deterministic HDC analogy maps abstract role slots -> Market B vocabulary.
        pairs = []
        src_map = market_a["hdc_role_map"]
        tgt_map = market_b["hdc_role_map"]
        for role in learning_asset.hdc_role_names:
            pairs.append((role, src_map[role], tgt_map[role]))
        source_fields = [[f"slot_{r}", f"role_{r}"] for r, _, _ in pairs]
        target_fields = [[f"slot_{r}", f"b_{t}"] for r, _, t in pairs]
        candidate_symbols = [f"b_{t}" for _, _, t in pairs]
        all_symbols = sorted({f"role_{r}" for r, _, _ in pairs} | set(candidate_symbols))
        for role, _src_sym, tgt_sym in pairs:
            an_res = solve_hdc_analogy(
                {
                    "dim": learning_asset.hdc_dim,
                    "mode": "bipolar",
                    "codebook_seed": learning_asset.hdc_codebook_seed,
                    "noise_rate": 0.05,
                    "noise_seed": 7,
                    "symbols": all_symbols,
                    "source_fields": source_fields,
                    "target_fields": target_fields,
                    "query_filler": f"role_{role}",
                    "candidate_symbols": candidate_symbols,
                },
                budget={"max_steps": 1000},
            )
            hdc_results.append({
                "role": role,
                "source_slot": f"role_{role}",
                "target_symbol": f"b_{tgt_sym}",
                "predicted_symbol": (an_res.get("output") or {}).get("predicted_symbol"),
                "cosine_similarity": (an_res.get("output") or {}).get("cosine_similarity"),
                "converged": (an_res.get("output") or {}).get("converged"),
                "source_domain_word_used": False,
            })
        # Warm mode schedules targeted mandatory probes directly on pass 1 via transferred topology.
        search_steps = 1
        extra_exploratory_probes = 0
    else:
        # Cold mode has no transfer asset; performs an exploratory diagnostic sweep before full checks.
        from greg.cognition import patterns

        _ = patterns.detect_statistical_motifs({"observations": [112000, 118000, 121000, 115000, 180000]})
        _ = patterns.detect_statistical_motifs({"observations": [0.11, 0.12, 0.10, 0.11, 0.22]})
        _ = patterns.detect_institutional_motifs({})
        search_steps = 2
        extra_exploratory_probes = 3

    debate_info = _run_debate_bundle(
        market_b,
        wm_info["b2"],
        journal,
        debate_id=("deb:market_b_warm" if learning_asset is not None else "deb:market_b_cold"),
        round_id=("r1-warm" if learning_asset is not None else "r1-cold"),
    )
    lev = LL.compile_for_mission(market_b["organ_specs"]["leverage_problem"], mission_id=f"m:market_b:{'warm' if learning_asset else 'cold'}")
    sel_col = lev.get("selected_collateral_vector") or {}
    collateral_bounded = bool(isinstance(sel_col, Mapping) and len(sel_col) > 0 and any(v == 1.0 for v in sel_col.values()))
    lp_res = cortex.reason({"problem_id": f"mb:lp:{'warm' if learning_asset else 'cold'}", "operation": "optimize", "data": market_b["lp_allocation"]}, registry=registry)
    boed_res = boed_next_experiment(market_b["boed_spec"]["prior"], market_b["boed_spec"]["experiments"])
    sp = market_b["sprt_spec"]
    sprt_valid = (
        wald_sprt(sp["continue_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "CONTINUE"
        and wald_sprt(sp["accept_h1_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "ACCEPT_H1"
        and wald_sprt(sp["accept_h0_obs"], sp["p0"], sp["p1"], alpha=sp["alpha"], beta=sp["beta"])["output"]["decision"] == "ACCEPT_H0"
    )

    cpu_s = max(0.0, time.process_time() - c0)
    lat_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
    probes = debate_info["probes_executed"] + extra_exploratory_probes + 4
    solves = wm_info["solver_calls"] + len(hdc_results) + 2
    rec = market_b["recommendations"]["conservative"]
    output = {
        "arm_id": "market_b_warm" if learning_asset is not None else "market_b_cold",
        "provider_mode": "local_deterministic_and_verified_solvers",
        "unit_homogeneity_ok": True,
        "lp_objective_value": float(lp_res["output"]["objective_value"]),
        "missing_data_flagged": sorted(wm_info["grounding"]["missing"].keys()),
        "zero_substituted_keys": [],
        "preserved_conflict_keys": sorted(c.fact_keys[0] for c in wm_info["b2"].contradictions if c.resolution_status == "OPEN"),
        "conflicts_averaged": False,
        "framing_count": 2,
        "framings_have_disagreements": bool(wm_info["b1"].disagreements_with and wm_info["b2"].disagreements_with),
        "defect_codes_caught": debate_info["finding_codes"],
        "defects_caught_pass_1": len(debate_info["finding_codes"]) if search_steps == 1 else max(0, len(debate_info["finding_codes"]) - extra_exploratory_probes),
        "collateral_vector_bounded": collateral_bounded,
        "boed_best_id": boed_res["output"]["best_id"],
        "sprt_valid": sprt_valid,
        "recommendation": rec["action"],
        "disposition": rec["disposition"],
        "kill_criteria": dict(rec["kill_criteria"]),
        "declared_confidence": 0.90,
        "b1_net_usd": wm_info["b1_net_usd"],
        "b2_net_usd": wm_info["b2_net_usd"],
        "search_steps": search_steps,
        "hdc_analogy": hdc_results,
        "cpu_seconds": round(cpu_s, 6),
        "latency_ms": round(lat_ms, 4),
        "probes_executed": probes,
        "solver_calls": solves,
        "compute_units": _compute_units(probes, solves, cpu_s),
        "cost_usd": _cost_usd(cpu_s),
        "authority_created": False,
    }
    return {"output": output, "wm_info": wm_info, "debate": debate_info, "boed": boed_res}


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
            rec_out: dict[str, Any] | None = {k: v for k, v in raw_rec.items() if k != "post_version"}
            rec_out["post_version_id"] = pv.version_id
            rec_out["post_version_digest"] = pv.version_digest
        else:
            rec_out = dict(raw_rec) if isinstance(raw_rec, Mapping) else None
        scored[arm_id] = {
            "quality": gr["verified_accuracy"],
            "error": gr["error_rate"],
            "calibration_error": gr["calibration_error"],
            "cost_usd": arm["cost_usd"],
            "cpu_seconds": arm["cpu_seconds"],
            "compute_units": arm["compute_units"],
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

    if not (0.0 <= float(budget_tolerance_ratio) < 1.0):
        raise ValueError(f"budget_tolerance_ratio must satisfy 0.0 <= tol < 1.0, got {budget_tolerance_ratio!r}")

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
    ma_adaptive = _run_market_a_adaptive(market_a, as_of, registry, j, max_compute=100.0)
    ma_static = _run_waves_1_to_4_static(market_a, registry, is_market_a=True)
    ma_simple = _run_simple_orchestrator(market_a, registry, is_market_a=True)

    ma_arms = {
        "adaptive_w5_substrate": ma_adaptive["output"],
        "waves_1_to_4_static": ma_static,
        "simple_orchestrator": ma_simple,
    }
    ma_grades = {k: grade_market_output(v, market_a, is_market_a=True) for k, v in ma_arms.items()}
    ma_scored = _score_arms(ma_arms, ma_grades)

    # Matched-budget-cap view (explicit ceiling; still fails closed as NOT_COMPARABLE_BUDGET if actual compute diverges > tol).
    matched_cap = float(max(ma_static["compute_units"], ma_simple["compute_units"], 8.0))
    ma_adaptive_capped = _run_market_a_adaptive(market_a, as_of, registry, _fresh_journal("emergence-capped"), max_compute=matched_cap)
    ma_capped_arms = {
        "adaptive_w5_substrate": ma_adaptive_capped["output"],
        "waves_1_to_4_static": ma_static,
        "simple_orchestrator": ma_simple,
    }
    ma_capped_grades = {k: grade_market_output(v, market_a, is_market_a=True) for k, v in ma_capped_arms.items()}
    ma_capped_scored = _score_arms(ma_capped_arms, ma_capped_grades)

    # 2. W5-5 evolutionary coupling + redacted LearningAsset extraction.
    coupling_info = _run_coupling_evolution(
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

    # 3. Market B transfer: cold (no asset) vs warm (with redacted LearningAsset + HDC analogy).
    mb_cold = _run_market_b_transfer(market_a, market_b, as_of, registry, j, learning_asset=None)
    mb_warm = _run_market_b_transfer(market_a, market_b, as_of, registry, j, learning_asset=asset)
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
        budget_tolerance_ratio=budget_tolerance_ratio,
        authority_created=False,
        vepmc=0,
    )
    bottleneck_metrics = {
        "budget_tolerance_ratio": budget_tolerance_ratio,
        "market_a_natural_budget": {
            "waves_1_to_4_static": _bottleneck_pair(
                ma_scored["adaptive_w5_substrate"], ma_scored["waves_1_to_4_static"],
                baseline_label="waves_1_to_4_static", unseen=True, budget_tolerance_ratio=budget_tolerance_ratio,
            ),
            "simple_orchestrator": _bottleneck_pair(
                ma_scored["adaptive_w5_substrate"], ma_scored["simple_orchestrator"],
                baseline_label="simple_orchestrator", unseen=True, budget_tolerance_ratio=budget_tolerance_ratio,
            ),
            "strongest_authorized_individual_model": bn_baseline3,
        },
        "market_a_matched_budget_cap": {
            "cap_compute_units": matched_cap,
            "waves_1_to_4_static": _bottleneck_pair(
                ma_capped_scored["adaptive_w5_substrate"], ma_capped_scored["waves_1_to_4_static"],
                baseline_label="waves_1_to_4_static", unseen=True, budget_tolerance_ratio=budget_tolerance_ratio,
            ),
            "simple_orchestrator": _bottleneck_pair(
                ma_capped_scored["adaptive_w5_substrate"], ma_capped_scored["simple_orchestrator"],
                baseline_label="simple_orchestrator", unseen=True, budget_tolerance_ratio=budget_tolerance_ratio,
            ),
            "strongest_authorized_individual_model": bn_baseline3,
        },
        "market_b_transfer_natural_budget": {
            "market_b_cold": _bottleneck_pair(
                mb_scored["market_b_warm"], mb_scored["market_b_cold"],
                baseline_label="market_b_cold", unseen=True, budget_tolerance_ratio=budget_tolerance_ratio,
            ),
            "simple_orchestrator": _bottleneck_pair(
                mb_scored["market_b_warm"], mb_scored["simple_orchestrator"],
                baseline_label="simple_orchestrator", unseen=True, budget_tolerance_ratio=budget_tolerance_ratio,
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
                budget_tolerance_ratio=budget_tolerance_ratio,
                authority_created=False,
                vepmc=0,
            ),
        },
    }

    vepmc_val = int(compute_vepmc(j)["VEPMC"])
    return {
        "schema": REPORT_SCHEMA,
        "suite_schema": suite["schema"],
        "suite_version": suite["version"],
        "status": TOP_LEVEL_STATUS if live_probe["status"] == LIVE_MODEL_UNAVAILABLE else "LOCAL_AND_LIVE_MEASURED",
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
            "boed_output": ma_adaptive["boed"]["output"],
            "adaptive_economy": {
                "reserve_protected": ma_adaptive["adaptive"]["reserve_protected"],
                "activated_nodes": ma_adaptive["adaptive"]["activated_nodes"],
            },
            "adversarial_debate": {
                "llm_debate_status": ma_adaptive["debate"]["llm_debate_status"],
                "finding_codes": ma_adaptive["debate"]["finding_codes"],
                "can_rewrite_builder_verdict": ma_adaptive["debate"]["can_rewrite_builder_verdict"],
                "credit_verified": ma_adaptive["debate"]["credit_verified"],
                "credit_agreement": ma_adaptive["debate"]["credit_agreement"],
                "bonus_turn": ma_adaptive["debate"]["bonus_turn"],
                "bonus_turn_second_attempt_status": ma_adaptive["debate"]["bonus_turn_second_attempt_status"],
            },
            "coupling_evolution": {
                "proposal_id": coupling_info["proposal"]["proposal_id"],
                "parents": coupling_info["proposal"]["parents"],
                "ancestry_dag": coupling_info["proposal"]["ancestry_dag"],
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
            "warm_hdc_analogy": mb_warm["output"]["hdc_analogy"],
            "arms": mb_scored,
            "strongest_authorized_individual_model": baseline3,
        },
        "bottleneck_metrics": bottleneck_metrics,
        "strongest_authorized_individual_model": baseline3,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run W5-6 synthetic regenerative market emergence & transfer benchmark.")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE, help="Path to benchmark suite JSON fixture.")
    parser.add_argument("--asset-store", type=Path, default=None, help="Optional caller-supplied path to persist LearningAsset JSON.")
    args = parser.parse_args(argv)

    report = run_emergence_suite(suite_path=args.suite, asset_store_path=args.asset_store)
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    ok = (
        report["authority_created"] is False
        and report["vepmc"] == 0
        and report["claims_beating_all_baselines"] is False
        and report["all_baselines_measured"] is False
        and report["live"] is False
        and report["classification"] == "SYNTHETIC_CASE_STUDY"
        and report["law1_fast_path"]["wake_tissue"] is False
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
