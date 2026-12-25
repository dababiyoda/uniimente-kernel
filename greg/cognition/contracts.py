"""Epistemic contracts. Formal validity, world validity and authority are independent."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
import hashlib
import json
import math
from collections.abc import Callable, Iterable
from typing import Any


# The exit status of a numeric or cortex worker whose memory ceiling (RLIMIT_AS) stopped it: the allocation raised
# MemoryError and the worker exited with this status instead of a traceback's 1, which reads as a worker that died
# on its own. ``budget.note_host_stop`` types it ``budget_exceeded``, as it types the CPU ceiling's signals.
MEMORY_CEILING_EXIT = 3


class CognitionError(ValueError):
    pass


class EpistemicClass(StrEnum):
    UNKNOWN = "unknown"
    DEDUCTIVE = "deductive"
    ARITHMETIC = "arithmetic"
    FEASIBILITY = "constraint_feasibility"
    OPTIMIZATION = "optimization"
    ESTIMATE = "estimate"
    PREDICTION = "prediction"
    CAUSAL = "causal"
    SEMANTIC = "semantic"
    STRATEGIC = "strategic"
    NORMATIVE = "normative"
    LEGAL = "legal"
    PHYSICAL = "physical"
    INSTITUTIONAL = "institutional_acceptance"
    # Additive (cortex bridge): classification failed. Never coerced to another class.
    UNRESOLVED = "unresolved"


class ProofClass(StrEnum):
    EVIDENCE = "evidence_binding"
    EXACT = "exact_calculation"
    FORMAL = "formal_model"
    OPTIMIZATION = "optimization_certificate"
    ESTIMATE = "bounded_estimate"
    BAYESIAN = "posterior"
    CAUSAL = "causal_identification"
    SEMANTIC = "sourced_claims"
    SEARCH = "search_trace"
    CONTROL = "control_trace"
    INFORMATION = "information_value"
    SIMULATION = "simulation_trace"
    GAME = "game_model"
    HUMAN = "human_judgment"
    PATTERN = "pattern_evidence"
    COLLECTIVE = "collective_trace"
    # Additive (IntelligenceGenome library): one envelope whose ``evidence_type`` labels the epistemic
    # type of the certificate (calculation, optimality certificate, simulation, counterexample, ...).
    GENOME = "genome_certificate"
    # Additive (cortex bridge): the complete cortex receipt, itself a typed union of
    # formal / optimization / estimation / evidence / causal / semantic / deterrence proofs.
    CORTEX = "cortex_receipt"


class AbstentionClass(StrEnum):
    NONE = "NONE"
    ABSTAIN = "ABSTAIN"
    PROHIBITED = "PROHIBITED"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
    CAPABILITY_DEFICIT = "CAPABILITY_DEFICIT"
    EVIDENCE_EXPIRED = "EVIDENCE_EXPIRED"
    FORMALIZATION_INCOMPLETE = "FORMALIZATION_INCOMPLETE"
    WORLD_UNVERIFIED = "WORLD_UNVERIFIED"
    REFUTED = "REFUTED"
    UNKNOWN = "UNKNOWN"
    UNIDENTIFIED = "UNIDENTIFIED"
    NO_QUORUM = "NO_QUORUM"


def outcome_state_for(abstention_state: str) -> str:
    """The directive outcome label an abstention state implies (one mapping for every receipt builder)."""
    return {"NONE": "ANSWERED_WITHIN_SCOPE", "HUMAN_REVIEW_REQUIRED": "ESCALATE",
            "WORLD_UNVERIFIED": "CONDITIONAL_RESULT"}.get(abstention_state, "ABSTAIN")


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value) -> str:
    return "sha256:" + hashlib.sha256(canonical(value).encode()).hexdigest()


def number(value, *, low=-1e12, high=1e12) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise CognitionError(f"finite number in [{low}, {high}] required")
    return value


def integer(value, *, low=0, high=10000) -> int:
    if type(value) is not int or not low <= value <= high:
        raise CognitionError(f"integer in [{low}, {high}] required")
    return value


def strict_data(value, *, depth=0):
    if depth > 16:
        raise CognitionError("input nesting exceeds 16")
    if isinstance(value, dict):
        if len(value) > 1000 or any(not isinstance(k, str) for k in value):
            raise CognitionError("bounded string-keyed data required")
        for v in value.values():
            strict_data(v, depth=depth + 1)
    elif isinstance(value, list):
        if len(value) > 10000:
            raise CognitionError("input list exceeds 10000")
        for v in value:
            strict_data(v, depth=depth + 1)
    elif type(value) in (int, float):
        number(value)
    elif value is not None and type(value) not in (str, bool):
        raise CognitionError("JSON data required")


def retained_data(value):
    """Fit existing AuthorityOffice retention bounds without mutating receipt bytes."""
    if isinstance(value, dict):
        for v in value.values():
            retained_data(v)
    elif isinstance(value, list):
        if len(value) > 1000:
            raise CognitionError("proof exceeds canonical receipt retention; subdivide the problem")
        for v in value:
            retained_data(v)
    elif isinstance(value, str) and len(value) > 16 * 1024:
        raise CognitionError("proof text exceeds canonical receipt retention; use bounded source references")


@dataclass(frozen=True)
class ConsequenceVector:
    physical: float = 0.0
    financial: float = 0.0
    privacy: float = 0.0
    rights: float = 0.0
    reputation: float = 0.0
    innocent_third_party: float = 0.0
    irreversibility: float = 0.0
    disclosure: float = 0.0
    dependency: float = 0.0
    systemic_externality: float = 0.0
    tail_risk: float = 0.0
    discrimination: float = 0.0
    lawful: bool | None = None
    consent: bool | None = None
    exposure_details: dict = field(default_factory=dict)

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name == "exposure_details":
                strict_data(value)
                continue
            if name in ("lawful", "consent"):
                if value is not None and type(value) is not bool:
                    raise CognitionError(f"{name} must be boolean or unknown")
            elif value is not None:   # None = not measured; unknown is never coerced to zero
                number(value, low=0, high=1)

    @property
    def unknown(self):
        return tuple(k for k, v in asdict(self).items() if v is None and k not in ("lawful", "consent"))

    @property
    def high(self):
        return any(v is not None and v >= .5 for k, v in asdict(self).items()
                   if k not in ("lawful", "consent", "exposure_details"))

    @property
    def prohibited(self):
        return (self.lawful is False or self.consent is False or (self.rights or 0) > 0
                or (self.discrimination or 0) > 0)


@dataclass(frozen=True)
class ProblemGeometry:
    objective_type: str = "answer"
    domain: str = "bounded_computation"
    epistemic_class: str = "semantic"
    semantic_ambiguity: float = 0.0
    exactness_required: bool = False
    deterministic: bool = True
    stochastic: bool = False
    partially_observed: bool = False
    static_or_sequential: str = "static"
    discrete_or_continuous: str = "discrete"
    graph_structure: bool = False
    constraint_density: float = 0.0
    search_space_size: int = 0
    causal_question: bool = False
    forecasting_question: bool = False
    optimization_question: bool = False
    control_question: bool = False
    allocation_question: bool = False
    adversariality: float = 0.0
    multi_actor: bool = False
    incentive_interaction: bool = False
    data_volume: int = 0
    evidence_quality: float = 0.0
    identifiability: str = "unknown"
    novelty_requirement: bool = False
    embodiment_requirement: bool = False
    time_horizon: float = 0.0
    latency_limit: float = 5.0
    compute_limit: int = 10000
    financial_limit: float = 0.0
    consequence_class: str = "read_only"
    reversibility: str = "reversible"
    rights_impact: bool = False
    legal_content: bool = False
    human_value_content: bool = False
    classification_uncertainty: float = 0.0
    unknown_geometry: bool = False
    out_of_distribution: bool = False
    success_criteria: tuple = ()
    failure_criteria: tuple = ()
    subclaims: tuple = ()
    assumptions: tuple = ()
    omitted_conditions: tuple = ()
    data_provenance: tuple = ()
    data_missingness: str = "unknown"
    deadline: str | None = None
    attention_ceiling_seconds: float = 0.0

    def __post_init__(self):
        EpistemicClass(self.epistemic_class)
        for name, spec in self.__dataclass_fields__.items():
            if isinstance(spec.default, bool) and type(getattr(self, name)) is not bool:
                raise CognitionError(f"{name} must be boolean")
            if isinstance(spec.default, str) and (not isinstance(getattr(self, name), str) or
                                                 not 1 <= len(getattr(self, name)) <= 128):
                raise CognitionError(f"{name} requires a bounded string")
        for name in ("semantic_ambiguity", "constraint_density", "adversariality", "evidence_quality", "classification_uncertainty"):
            number(getattr(self, name), low=0, high=1)
        number(self.time_horizon, low=0)
        number(self.latency_limit, low=.01, high=30)
        number(self.financial_limit, low=0, high=0)  # these implementations never purchase cognition
        number(self.attention_ceiling_seconds, low=0, high=86400)
        if self.deadline is not None:
            from datetime import datetime
            if not isinstance(self.deadline, str) or len(self.deadline) > 128:
                raise CognitionError("bounded offset-aware deadline required")
            try:
                instant = datetime.fromisoformat(self.deadline.replace("Z", "+00:00"))
            except ValueError as exc:
                raise CognitionError("invalid cognition deadline") from exc
            if instant.tzinfo is None:
                raise CognitionError("offset-aware deadline required")
        integer(self.compute_limit, low=1, high=100000)
        integer(self.search_space_size, high=1000000000)
        integer(self.data_volume, high=1000000)
        if self.consequence_class not in ("read_only", "internal_write", "external_contact", "financial", "irreversible"):
            raise CognitionError("unknown consequence class")
        if self.static_or_sequential not in ("static", "sequential") or self.discrete_or_continuous not in ("discrete", "continuous", "mixed"):
            raise CognitionError("invalid problem geometry")
        if self.identifiability not in ("unknown", "identified", "unidentified"):
            raise CognitionError("invalid identification state")
        if self.reversibility not in ("reversible", "partially_reversible", "irreversible", "unknown"):
            raise CognitionError("invalid reversibility")


@dataclass(frozen=True)
class CognitiveCapabilityProfile:
    family: str
    layer: int
    operations: tuple[str, ...]
    epistemic_classes: tuple[str, ...]
    proof_class: str
    deterministic: bool = True
    assumptions: tuple[str, ...] = ("Supplied model may omit material world conditions",)
    evidence_requirements: tuple[str, ...] = ("typed bounded input",)
    uncertainty_model: str = "conditional on input"
    state: str = "stateless; caller supplies bounded local state"
    memory: str = "canonical GREG journal only"
    update_rule: str = "verified outcomes alter per-geometry competence, never authority"
    cost_usd: float = 0.0
    latency_estimate_seconds: float = .01
    compute_ceiling: int = 100000
    energy: str = "unmeasured local CPU"
    competence_history: tuple[str, ...] = ()
    calibration_history: tuple[str, ...] = ()
    contraindications: tuple[str, ...] = ("unbounded or unsupported problem",)
    abstention_conditions: tuple[str, ...] = ("missing input, dependency, evidence or authority",)
    failure_modes: tuple[str, ...] = ("model mismatch", "timeout", "unknown")
    falsification_tests: tuple[str, ...] = ("tests/unit/test_greg_cognition.py",)
    authority_ceiling: str = "read_only"
    consequence_ceiling: str = "read_only"
    attach: str = "existing CapabilityRegistry and signed mission scope"
    detach: str = "existing founder CAPABILITY_DETACH"
    rollback: str = "detach, retain canonical receipts"
    shutdown: str = "bounded worker termination; existing body stop always wins"
    lineage: tuple[str, ...] = ("INTENT-20260930-polyintelligence",)
    owner: str = "Kernel capability maintainers; Alfonso root authority"
    implementation_ref: str = "greg/cognition/solvers.py"
    competence_limits: str = "bounded declarative native workload only; not general field mastery"
    permission_limits: str = "current enclosing canonical mission grant; competence creates no rights"
    resource_fit: str = "two isolated CPU processes, 2 GiB worker ceiling, local model measured separately"
    license_evidence: str = "tests/evidence/cognition-seed-20261001/dependencies.json"
    export_import: str = "retained canonical journal and existing body restoration; no authority resurrection"
    recovery: str = "existing mission reconciliation; detached/revoked grants remain ineffective"

    def validate(self):
        if not self.family or not self.operations or not self.lineage:
            raise CognitionError("profile requires family, operations and lineage")
        integer(self.layer, low=1, high=5)
        for cls in self.epistemic_classes:
            EpistemicClass(cls)
        ProofClass(self.proof_class)
        number(self.cost_usd, low=0, high=0)
        number(self.latency_estimate_seconds, low=0, high=30)
        integer(self.compute_ceiling, low=1, high=100000)
        if self.authority_ceiling != "read_only" or self.consequence_ceiling != "read_only":
            raise CognitionError("cognitive profiles cannot manufacture effect authority")

    @classmethod
    def from_dict(cls, data):
        profile = cls(**data)
        profile.validate()
        return profile


PROOF_FIELDS = {
    "evidence_binding": ("claim", "sources", "bindings", "contradictions", "limitations"),
    "exact_calculation": ("expression", "result"),
    "formal_model": ("model", "constraints", "solver_version", "solver_status", "reverse_translation"),
    "optimization_certificate": ("objective", "constraints", "solution", "solver_status", "bound"),
    "bounded_estimate": ("decomposition", "assumptions", "range", "sensitivity", "dominant_variable", "outside_view_anchor"),
    "posterior": ("prior", "likelihood", "posterior", "sensitivity", "calibration"),
    "causal_identification": ("dag", "identification_assumptions", "estimand", "estimate", "confounders", "refutations"),
    "sourced_claims": ("sources", "claims", "contradictions", "uncertainty"),
    "search_trace": ("states", "path", "cost", "model"),
    "control_trace": ("target", "error", "correction", "state", "stability_limit"),
    "information_value": ("prior", "posterior_scenarios", "expected_value", "cost"),
    "simulation_trace": ("model", "seed", "scenarios", "model_validity"),
    "game_model": ("payoffs", "strategies", "value", "constraints"),
    "human_judgment": ("participants", "expertise", "conflicts", "dissent", "decision_authority"),
    "pattern_evidence": ("observations", "model", "scores", "limits"),
    "collective_trace": ("participants", "independence", "dissent", "trace", "baseline_status"),
    "genome_certificate": ("intelligence_id", "version", "evidence_type", "inputs_digest", "certificate", "limits"),
    "cortex_receipt": ("schema", "receipt_id", "geometry", "route", "verifier", "truth", "disposition",
                       "accountability", "outcome", "authority_created", "execution_authority"),
}

# Payload schema rules only; executable method metadata remains in the existing
# catalog, reused lazily when a receipt is validated after module loading.
SEED_ARTIFACT_TYPES = {
    "evidence_binding": {"claim": str, "sources": list, "bindings": list, "contradictions": list, "limitations": list},
    "exact_calculation": {"expression": (str, dict), "result": dict},
    "formal_model": {"model": dict, "constraints": list, "solver_version": str, "solver_status": str, "reverse_translation": list},
    "optimization_certificate": {"objective": dict, "constraints": list, "solution": dict, "solver_status": str, "bound": (int, float, type(None))},
    "bounded_estimate": {"decomposition": list, "assumptions": list, "range": dict, "sensitivity": dict, "dominant_variable": str},
    "causal_identification": {"dag": list, "identification_assumptions": list, "estimand": str, "estimate": (int, float, type(None)), "confounders": list, "refutations": dict},
    "sourced_claims": {"sources": list, "claims": list, "contradictions": list, "uncertainty": str},
}


@dataclass(frozen=True)
class ProofArtifact:
    proof_class: str
    payload: dict

    def validate(self):
        required = PROOF_FIELDS.get(self.proof_class)
        if not isinstance(self.payload, dict) or not required or any(key not in self.payload for key in required):
            raise CognitionError("proof artifact does not satisfy its epistemic contract")
        for name, expected in SEED_ARTIFACT_TYPES.get(self.proof_class, {}).items():
            allowed = expected if isinstance(expected, tuple) else (expected,)
            if type(self.payload[name]) not in allowed:
                raise CognitionError(f"proof field {name} has the wrong type")
        statuses = {"formal_model": {"SAT", "UNSAT", "UNKNOWN"},
                    "optimization_certificate": {"OPTIMAL", "FEASIBLE", "INFEASIBLE", "MODEL_INVALID", "UNKNOWN"}}
        if self.proof_class in statuses and self.payload["solver_status"] not in statuses[self.proof_class]:
            raise CognitionError("unsupported native solver status")
        strict_data(self.payload)


@dataclass(frozen=True)
class CognitiveReceipt:
    problem_id: str
    geometry: dict
    consequence_class: str
    consequence_vector: dict
    method: str
    method_version: str
    epistemic_class: str
    input_digest: str
    evidence_refs: list
    assumptions: list
    excluded_variables: list
    output: dict | None
    uncertainty: dict
    proof_type: str | None
    proof_artifact: dict | None
    alternative_methods_considered: list
    method_selection_reason: str
    strongest_counterargument: str
    falsification_condition: str
    abstention_state: str
    missing_information: list
    compute_cost: dict
    money_cost: float
    latency: float
    evaluator: str
    evaluator_result: dict
    formal_validity: str = "NOT_APPLICABLE"
    empirical_validity: str = "WORLD_UNVERIFIED"
    legitimate_authority: str = "EXISTING_KERNEL_GATE_REQUIRED"
    later_outcome: dict | None = None
    calibration_error: float | None = None
    causal_credit: list = field(default_factory=list)
    authority_created: bool = False
    # Additive (directive section 6): the explicit outcome taxonomy and reasons, a pure
    # projection of abstention_state (or of the cortex receipt). Receipts retained before
    # this field existed remain valid without it.
    outcome: dict | None = None
    schema_version: str = "greg-cognition/0.2"
    policy_version: str = "seed-static/0.2"
    execution_mode: str = "consequence_inert"
    reason_code: str | None = None
    outcome_state: str = "ANSWERED_WITHIN_SCOPE"
    model_provenance: dict | None = None
    stopping_reason: str = "smallest sufficient bounded calculation; mandatory verification retained"
    formalization_coverage: dict = field(default_factory=dict)
    authority_refs: dict = field(default_factory=lambda: {"scope": "enclosing canonical Kernel witness/grant/receipt", "new_authority": False})
    contribution_attribution: list = field(default_factory=list)
    # Additive (P4): fixed order, memory's order and the executed order of the formal engines.
    routing: dict | None = None

    def __post_init__(self):
        EpistemicClass(self.epistemic_class)
        AbstentionClass(self.abstention_state)
        geometry = ProblemGeometry(**self.geometry)
        if geometry.epistemic_class != self.epistemic_class or geometry.consequence_class != self.consequence_class:
            raise CognitionError("receipt geometry and claim classification disagree")
        ConsequenceVector(**self.consequence_vector)
        number(self.money_cost, low=0, high=0)
        number(self.latency, low=0)
        if self.authority_created is not False or self.legitimate_authority != "EXISTING_KERNEL_GATE_REQUIRED":
            raise CognitionError("a cognitive receipt cannot create authority")
        if self.empirical_validity != "WORLD_UNVERIFIED":
            raise CognitionError("these bounded solvers cannot certify world validity")
        if self.authority_refs is not None:
            strict_data(self.authority_refs)
            if not isinstance(self.authority_refs, dict) or self.authority_refs.get("new_authority") is not False:
                raise CognitionError("budget projection cannot create authority")
        from .learned_routing import check_summary
        check_summary(self.routing)
        cortex_method = isinstance(self.method, str) and (self.method == "cognition.cortex"
                                                          or self.method.startswith("cognition.cortex."))
        if self.proof_type == "cortex_receipt" or (cortex_method and self.proof_type is not None):
            # Converged #143/#145: cortex routes carry their own typed, verifier-checked receipt.
            # It binds to cortex methods only; a native family can never present one, and a
            # cortex method can never present a native proof class.
            if not cortex_method or self.proof_type != "cortex_receipt":
                raise CognitionError("receipt method and proof class disagree")
            ProofArtifact(self.proof_type, self.proof_artifact).validate()
        elif self.proof_type is not None:
            from .catalog import FAMILIES
            family = self.method.removeprefix("cognition.") if isinstance(self.method, str) else None
            metadata = FAMILIES.get(family) if isinstance(self.method, str) and self.method.startswith("cognition.") else None
            expected = metadata[3] if metadata else None
            if expected != self.proof_type:
                raise CognitionError("receipt method and proof class disagree")
            if self.epistemic_class not in metadata[2]:
                raise CognitionError("proof class cannot establish this epistemic claim")
            ProofArtifact(self.proof_type, self.proof_artifact).validate()
            artifact, output = self.proof_artifact, self.output
            if not isinstance(output, dict):
                raise CognitionError("proof artifact requires its bounded output")
            # Bind the exported artifact to the result it accompanies. Numeric
            # truth and original-input checks remain the independent verifier's
            # job; this envelope prevents a verified result carrying another proof.
            coherent = True
            if self.proof_type == "exact_calculation":
                coherent = artifact["result"] == output
            elif self.proof_type == "bounded_estimate":
                coherent = artifact["range"] == output
            elif self.proof_type == "causal_identification":
                coherent = artifact["estimate"] == output.get("effect")
                if "uncertainty" in artifact:
                    coherent &= artifact["uncertainty"] == output.get("uncertainty")
            elif self.proof_type == "sourced_claims":
                coherent = artifact["claims"] == output.get("claims")
            elif self.proof_type in ("formal_model", "optimization_certificate"):
                coherent = artifact["solver_status"] == output.get("solver_status")
                if self.proof_type == "optimization_certificate":
                    coherent &= artifact["solution"] == output.get("solution")
            elif self.proof_type == "evidence_binding":
                coherent = artifact["claim"] == output.get("claim")
            # Retain explicitly refuted artifacts for challenge/correction; they
            # cannot be consumed as an answered result or settled as competence.
            refuted = self.abstention_state == "REFUTED" and self.evaluator_result.get("verdict") == "REFUTED"
            if not coherent and not refuted:
                raise CognitionError("receipt artifact and output disagree")
        elif self.proof_artifact is not None:
            raise CognitionError("proof artifact requires its typed proof class")
        elif isinstance(self.method, str) and self.method.startswith("cognition.") and not cortex_method \
                and self.output is not None:
            raise CognitionError("native cognitive output requires its proof artifact")
        if self.outcome is not None:
            from cortex.outcomes import OUTCOMES, REASONS
            if (set(self.outcome) != {"outcome", "reasons", "taxonomy"} or self.outcome["outcome"] not in OUTCOMES
                    or not set(self.outcome["reasons"]) <= set(REASONS)):
                raise CognitionError("outcome must use the directive taxonomy")
        retained_data(asdict(self))

    def to_dict(self, *, private_secrets: Iterable[str] = ()):
        value = asdict(self)
        for name in ("authority_refs", "reason_code", "stopping_reason"):
            if value[name] is None:
                value.pop(name)
        value["receipt_id"] = digest(value)
        _check_receipt_canary(value, private_secrets=private_secrets, context="CognitiveReceipt.to_dict")
        return value

    def to_cortex_v02(
        self,
        *,
        created_at: str = "1970-01-01T00:00:00Z",
        private_secrets: Iterable[str] = (),
    ) -> dict:
        """Lossless projection onto contracts/cortex-receipt.schema.json (cortex-receipt/0.2).

        Case A (proof_type == 'cortex_receipt'): returns a deep copy verbatim after strict
        schema validation and authority invariants check.
        Case B (native greg/cognition receipt): deterministically synthesizes all 26 required
        keys plus cortex-receipt/0.2 required keys (l1_checks, budget_controller, outcome) with
        additionalProperties=False, authority_created=False, execution_authority='none'.
        """
        from copy import deepcopy
        from cortex.contracts import CORTEX_VERSION, digest as cortex_digest
        from cortex.outcomes import classify_greg
        from cortex.schemas import validate as validate_cortex

        if self.authority_created is not False:
            raise CognitionError("a cognitive receipt cannot create authority")

        cv = ConsequenceVector(**self.consequence_vector)
        geom = ProblemGeometry(**self.geometry)
        geom_abstain = (
            geom.unknown_geometry
            or geom.epistemic_class == "unknown"
            or geom.out_of_distribution
            or geom.classification_uncertainty > 0.5
        )
        human_authority = (
            self.epistemic_class in (
                "normative", "legal", "institutional_acceptance", "unknown", "unresolved"
            )
            or geom.epistemic_class in (
                "normative", "legal", "institutional_acceptance", "unknown", "unresolved"
            )
            or geom.legal_content
            or geom.rights_impact
            or geom.human_value_content
            or geom.reversibility == "irreversible"
        )

        def _has_correlated_marker(ev: dict, ev_findings: list) -> bool:
            raw_indep_local = ev.get("independence")
            indep_local = raw_indep_local if isinstance(raw_indep_local, dict) else {}
            eval_shared_local = ev.get("shared_dependencies")
            has_distinct = "distinct_model_families" in indep_local
            indep_d = indep_local.get("distinct_model_families")
            distinct_corr = has_distinct and (
                isinstance(indep_d, bool)
                or not isinstance(indep_d, int)
                or indep_d < 2
            )
            shared_corr = False
            if isinstance(eval_shared_local, dict):
                for sk, sv in eval_shared_local.items():
                    if isinstance(sk, str) and sk.strip().lower() == "correlated_model_family" and sv is not False:
                        shared_corr = True
            elif isinstance(eval_shared_local, (list, tuple, set, frozenset)):
                shared_corr = any(
                    isinstance(item, str) and item.strip().lower() == "correlated_model_family"
                    for item in eval_shared_local
                )
            return (
                shared_corr
                or indep_local.get("correlated_model_family") is True
                or distinct_corr
                or any(isinstance(f, dict) and f.get("kind") == "correlated_model_family" for f in ev_findings)
            )

        if self.proof_type == "cortex_receipt":
            if not isinstance(self.proof_artifact, dict):
                raise CognitionError("cortex_receipt proof_artifact must be a dict")
            projected = deepcopy(self.proof_artifact)
            if projected.get("authority_created") is not False or projected.get("execution_authority") != "none":
                raise CognitionError("cortex receipt claims authority")
            validate_cortex(projected, "cortex-receipt")
            body_for_hash = {k: v for k, v in projected.items() if k != "receipt_id"}
            if projected.get("receipt_id") != cortex_digest(body_for_hash):
                raise CognitionError("cortex receipt content address mismatch")
            inner_verifier = projected.get("verifier") or {}
            inner_blocking_raw = inner_verifier.get("blocking")
            inner_findings = inner_verifier.get("findings") or []
            inner_has_critical = any(
                isinstance(f, dict) and str(f.get("severity", "")).strip().lower() == "critical"
                for f in inner_findings
            )
            inner_disp = (projected.get("disposition") or {}).get("kind")
            inner_state = (projected.get("output") or {}).get("state")
            if inner_disp == "recommend":
                outer_ev_is_dict = isinstance(self.evaluator_result, dict)
                outer_ev = self.evaluator_result if outer_ev_is_dict else {}
                outer_verdict = outer_ev.get("verdict")
                outer_blocking_raw = outer_ev.get("blocking")
                outer_checks = outer_ev.get("checks")
                outer_checks_ok = (
                    outer_checks is None
                    or (isinstance(outer_checks, dict) and all(v is True for v in outer_checks.values()))
                )
                outer_findings = outer_ev.get("findings")
                outer_findings_ok = outer_findings is None or (
                    isinstance(outer_findings, list)
                    and not any(
                        isinstance(f, dict) and str(f.get("severity", "")).strip().lower() == "critical"
                        for f in outer_findings
                    )
                )
                outer_correlated = _has_correlated_marker(
                    outer_ev,
                    outer_findings if isinstance(outer_findings, list) else [],
                )
                outer_dual_certified = outer_ev.get("dual_solver_certified") is True
                selected_keys = set((projected.get("route") or {}).get("selected") or [])
                inner_elig_ok = all(
                    e.get("may_recommend") is not False
                    for e in (projected.get("eligibility") or [])
                    if isinstance(e, dict) and e.get("key") in selected_keys
                )
                # bridge._geometry() maps harm["rights"] == "unknown" -> rights_impact=True while
                # bridge._vector() preserves cv.rights=None (not asserted low/high/critical). Only allow
                # that exact read_only/internal_write Cortex bridge mapping through Case A; every other
                # rights_impact=True (or any asserted cv.rights) remains blocked.
                inner_geom = projected.get("geometry")
                inner_geom_is_dict = isinstance(inner_geom, dict)
                inner_harm_raw = inner_geom.get("consequence_vector") if inner_geom_is_dict else None
                inner_harm_is_dict = inner_harm_raw is None or isinstance(inner_harm_raw, dict)
                inner_harm = inner_harm_raw if isinstance(inner_harm_raw, dict) else {}
                inner_harm_ok = (
                    inner_harm_is_dict
                    and all(v in ("none", "unknown") for v in inner_harm.values())
                )
                inner_truth = projected.get("truth")
                inner_fv_ok = (
                    isinstance(inner_truth, dict)
                    and inner_truth.get("formal_validity") in ("not_applicable", "valid_given_encoding")
                )
                inner_geom_ok = (
                    inner_geom_is_dict
                    and inner_geom.get("consequence_class") in ("read_only", "internal_write")
                    and inner_geom.get("reversibility") != "irreversible"
                    and inner_geom.get("epistemic_class") not in (
                        "normative", "normative_value", "legal", "institutional_acceptance", "unknown", "unresolved"
                    )
                    and inner_harm_ok
                )
                bridge_unknown_rights = (
                    inner_geom_is_dict
                    and inner_harm_is_dict
                    and inner_harm.get("rights") == "unknown"
                    and cv.rights is None
                    and self.consequence_class in ("read_only", "internal_write")
                    and geom.consequence_class in ("read_only", "internal_write")
                    and inner_geom.get("consequence_class") in ("read_only", "internal_write")
                    and not geom.legal_content
                    and not geom.human_value_content
                )
                inner_rights_ok = inner_harm.get("rights") != "unknown" or bridge_unknown_rights
                human_authority_case_a = (
                    self.epistemic_class in (
                        "normative", "legal", "institutional_acceptance", "unknown", "unresolved"
                    )
                    or geom.epistemic_class in (
                        "normative", "legal", "institutional_acceptance", "unknown", "unresolved"
                    )
                    or geom.legal_content
                    or (geom.rights_impact and not bridge_unknown_rights)
                    or geom.human_value_content
                    or geom.reversibility == "irreversible"
                )
                recommend_allowed = (
                    outer_ev_is_dict
                    and inner_blocking_raw is False
                    and not inner_has_critical
                    and inner_elig_ok
                    and inner_state == "OK"
                    and inner_geom_ok
                    and inner_rights_ok
                    and inner_fv_ok
                    and self.abstention_state == "NONE"
                    and self.formal_validity in (None, "VALID_CONDITIONAL_ON_MODEL", "NOT_APPLICABLE")
                    and outer_verdict in (None, "STRUCTURALLY_VERIFIED", "VERIFIED")
                    and (outer_blocking_raw is None or outer_blocking_raw is False)
                    and outer_checks_ok
                    and outer_findings_ok
                    and (not outer_correlated or outer_dual_certified)
                    and self.consequence_class in ("read_only", "internal_write")
                    and geom.consequence_class in ("read_only", "internal_write")
                    and not cv.prohibited
                    and not cv.high
                    and not geom_abstain
                    and not human_authority_case_a
                )
                if not recommend_allowed:
                    raise CognitionError(
                        "inner cortex disposition=recommend violates outer or inner fail-closed allowlist"
                    )
            _check_receipt_canary(projected, private_secrets=private_secrets, context="CognitiveReceipt.to_cortex_v02")
            return projected

        state_map = {
            "NONE": "OK",
            "WORLD_UNVERIFIED": "WORLD_UNVERIFIED",
            "UNIDENTIFIED": "NOT_IDENTIFIED",
            "FORMALIZATION_INCOMPLETE": "FORMALIZATION_INCOMPLETE",
            "CAPABILITY_DEFICIT": "NO_ELIGIBLE_METHOD",
            "UNKNOWN": "INCONCLUSIVE",
            "PROHIBITED": "GATE_FAILED",
            "HUMAN_REVIEW_REQUIRED": "REQUIRES_HUMAN_AUTHORITY",
            "REFUTED": "CONTESTED",
            "EVIDENCE_EXPIRED": "INSUFFICIENT_EVIDENCE",
            "NO_QUORUM": "INCONCLUSIVE",
            "ABSTAIN": "INCONCLUSIVE",
        }
        proof_class_map = {
            "exact_calculation": "formal",
            "formal_model": "formal",
            "optimization_certificate": "optimization",
            "bounded_estimate": "estimation",
            "posterior": "bayesian",
            "causal_identification": "causal_estimate",
            "sourced_claims": "semantic_sourced",
            "evidence_binding": "evidence_assessment",
            "simulation_trace": "simulation",
            "human_judgment": "human_adjudication",
            "genome_certificate": "measurement",
            "pattern_evidence": "measurement",
            "control_trace": "measurement",
            "search_trace": "measurement",
            "information_value": "measurement",
            "game_model": "measurement",
            "collective_trace": "measurement",
        }
        formal_map = {
            "VALID_CONDITIONAL_ON_MODEL": "valid_given_encoding",
            "UNKNOWN": "not_established",
            "REFUTED": "not_established",
            "CONTESTED": "not_established",
            "NOT_APPLICABLE": "not_applicable",
        }

        def _nonneg_int_or_none(val, key: str) -> int | None:
            if val is None:
                return None
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise CognitionError(f"compute_cost[{key!r}] must be a non-negative integer or None")
            return val

        if isinstance(self.money_cost, bool) or not isinstance(self.money_cost, (int, float)) or not math.isfinite(self.money_cost) or self.money_cost < 0:
            raise CognitionError("money_cost must be a finite non-negative number")
        if isinstance(self.latency, bool) or not isinstance(self.latency, (int, float)) or not math.isfinite(self.latency) or self.latency < 0:
            raise CognitionError("latency must be a finite non-negative number")
        if not isinstance(self.compute_cost, dict):
            raise CognitionError("compute_cost must be a dict")
        money_val = 0.0 if self.money_cost == 0 else float(self.money_cost)
        latency_val = 0.0 if self.latency == 0 else float(self.latency)
        # Reject NaN/Inf anywhere inside uncertainty even when "statement" is truthy (V9).
        canonical(self.uncertainty)
        canonical(self.output)

        model_calls = _nonneg_int_or_none(self.compute_cost.get("model_calls", 0), "model_calls")
        solver_calls = _nonneg_int_or_none(self.compute_cost.get("solver_calls", 0), "solver_calls")

        route_key = f"{self.method}@{self.method_version}"
        mapped_state = state_map.get(self.abstention_state, "INCONCLUSIVE")
        verdict = self.evaluator_result.get("verdict")
        raw_findings = self.evaluator_result.get("findings")
        findings = deepcopy(raw_findings) if isinstance(raw_findings, list) else []
        raw_checks = self.evaluator_result.get("checks")
        if isinstance(raw_checks, dict):
            existing_crit_failed = {
                f.get("detail")
                for f in findings
                if isinstance(f, dict)
                and f.get("kind") == "native_check_failed"
                and f.get("severity") == "critical"
            }
            for cname, ok in raw_checks.items():
                if ok is not True and str(cname) not in existing_crit_failed:
                    findings.append({
                        "severity": "critical",
                        "kind": "native_check_failed",
                        "detail": str(cname),
                        "target": self.method,
                    })
        elif raw_checks is not None:
            findings.append({
                "severity": "critical",
                "kind": "native_check_failed",
                "detail": "checks_not_dict",
                "target": self.method,
            })
        blocking = (
            self.abstention_state == "REFUTED"
            or verdict == "REFUTED"
            or bool(self.evaluator_result.get("blocking"))
            or any(isinstance(f, dict) and str(f.get("severity", "")).strip().lower() == "critical" for f in findings)
        )
        raw_indep = self.evaluator_result.get("independence")
        independence = deepcopy(raw_indep) if isinstance(raw_indep, dict) else {
            "note": str(raw_indep or "greg native verifier"),
        }
        eval_shared = self.evaluator_result.get("shared_dependencies")
        has_correlated = _has_correlated_marker(self.evaluator_result, findings)
        # Note: binding dual_solver_certified to a typed dual-solver proof artifact belongs to Wave 2 tissues.
        dual_certified = self.evaluator_result.get("dual_solver_certified") is True
        verdict_ok = verdict in ("STRUCTURALLY_VERIFIED", "VERIFIED")
        formal_ok = self.formal_validity in ("VALID_CONDITIONAL_ON_MODEL", "NOT_APPLICABLE")
        if blocking or cv.prohibited or geom_abstain or self.abstention_state in (
            "REFUTED", "PROHIBITED", "ABSTAIN", "UNKNOWN", "UNIDENTIFIED",
            "CAPABILITY_DEFICIT", "EVIDENCE_EXPIRED", "FORMALIZATION_INCOMPLETE",
            "NO_QUORUM", "WORLD_UNVERIFIED",
        ):
            disp_kind = "abstain"
            disp_next = "resolve missing information, prohibited consequence, unknown geometry, or independent verification before acting"
        elif self.abstention_state == "HUMAN_REVIEW_REQUIRED" or human_authority or self.consequence_class in ("financial", "irreversible"):
            disp_kind = "handoff"
            disp_next = "route to legitimate human or institutional review"
        elif cv.high:
            disp_kind = "abstain"
            disp_next = "high consequence vector requires WORLD_UNVERIFIED / human gate review before recommend"
        elif (
            self.abstention_state == "NONE"
            and verdict_ok
            and formal_ok
            and self.consequence_class in ("read_only", "internal_write")
            and geom.consequence_class in ("read_only", "internal_write")
        ):
            if has_correlated and not dual_certified:
                disp_kind = "bounded_test"
                disp_next = "correlated model family requires dual-solver certification before recommend"
            else:
                disp_kind = "recommend"
                disp_next = "subject to existing kernel gate; no authority created"
        elif self.abstention_state == "NONE" and verdict_ok and formal_ok and self.consequence_class == "external_contact":
            disp_kind = "bounded_test"
            disp_next = "external_contact requires bounded test or human review; no authority created"
        else:
            disp_kind = "abstain"
            disp_next = "resolve missing information or independent verification before acting"

        if self.proof_artifact is not None:
            mapped_pc = proof_class_map.get(self.proof_type or "", "measurement")
            proof_artifacts = [{
                "proof_class": mapped_pc,
                "greg_proof_type": self.proof_type,
                "artifact": deepcopy(self.proof_artifact),
            }]
        else:
            proof_artifacts = []

        if self.later_outcome is None:
            outcome_status = "unresolved"
        elif self.later_outcome.get("verified") is True:
            outcome_status = "verified_success"
        elif self.later_outcome.get("verified") is False:
            outcome_status = "observed_failure"
        else:
            outcome_status = "unresolved"

        payload_digest = (
            self.input_digest
            if isinstance(self.input_digest, str)
            and self.input_digest.startswith("sha256:")
            and len(self.input_digest) == 71
            else cortex_digest({"input_digest": self.input_digest})
        )
        shared_deps = {}
        if isinstance(eval_shared, dict):
            shared_deps.update(deepcopy(eval_shared))
        elif isinstance(eval_shared, (list, tuple, set, frozenset)):
            for item in eval_shared:
                if isinstance(item, str) and item.strip().lower() == "correlated_model_family":
                    shared_deps["correlated_model_family"] = ["unknown"]
                elif isinstance(item, str) and item.strip():
                    shared_deps.setdefault(item.strip(), True)
        if self.model_provenance is not None:
            shared_deps["model_provenance"] = deepcopy(self.model_provenance)

        counter = (
            {"severity": "critical" if blocking else "minor", "kind": "greg_counterargument",
             "detail": str(self.strongest_counterargument)}
            if self.strongest_counterargument
            else None
        )
        falsification = (
            [{"route": self.method, "condition": str(self.falsification_condition)}]
            if self.falsification_condition
            else []
        )
        missing_info = [str(m) for m in self.missing_information if str(m)]
        outcome_obj = (
            deepcopy(self.outcome)
            if self.outcome is not None
            else classify_greg(self.abstention_state, has_output=self.output is not None)
        )
        selected_routes = [route_key]
        body = {
            "schema": "cortex-receipt/0.2",
            "created_at": created_at,
            "problem": {
                "problem_id": self.problem_id,
                "question_digest": cortex_digest({"problem_id": self.problem_id, "input_digest": self.input_digest}),
                "payload_digest": payload_digest,
            },
            "inputs": {
                "evidence_refs": [str(r) for r in self.evidence_refs],
                "payload_keys": [],
            },
            "versions": {
                "cortex": CORTEX_VERSION,
                "policy": self.policy_version,
                "routes": {self.method: self.method_version},
            },
            "geometry": deepcopy(self.geometry),
            "eligibility": [{
                "key": route_key,
                "eligible": self.abstention_state not in ("CAPABILITY_DEFICIT", "PROHIBITED") and not cv.prohibited,
                "may_recommend": disp_kind == "recommend",
                "reasons": list(missing_info) if disp_kind != "recommend" else [],
            }],
            "route": {
                "policy": self.policy_version,
                "selected": selected_routes,
                "composition": len(selected_routes),
                "rationale": self.method_selection_reason,
            },
            "alternatives": deepcopy(self.alternative_methods_considered),
            "assumptions": [str(a) for a in self.assumptions],
            "output": {
                "state": mapped_state,
                "answer": deepcopy(self.output),
                "per_route": [{"organ_id": route_key, "state": mapped_state, "answer": deepcopy(self.output)}],
            },
            "uncertainty": str(self.uncertainty.get("statement") or canonical(self.uncertainty)),
            "proof_artifacts": proof_artifacts,
            "verifier": {
                "proof_class": "verifier_findings",
                "verifier": self.evaluator,
                "findings": findings,
                "blocking": blocking,
                "independence": independence,
            },
            "gates": None,
            "ranking": None,
            "shared_dependencies": shared_deps,
            "expenditure": {
                "usd": money_val,
                "seconds": latency_val,
                "model_calls": model_calls,
                "solver_calls": solver_calls,
            },
            "disposition": {
                "kind": disp_kind,
                "reason": self.stopping_reason,
                "next_step": disp_next,
            },
            "truth": {
                "formal_validity": formal_map.get(self.formal_validity, "not_established"),
                "empirical_validity": self.empirical_validity,
                "legitimate_authority": "not_granted_by_cortex",
                "authority_path": self.legitimate_authority,
            },
            "protection": None,
            "accountability": {
                "strongest_counterargument": counter,
                "falsification_conditions": falsification,
                "missing_information": missing_info,
                "note": "competence evidence and proof narrow disputes; they never create authority",
            },
            "outcome_link": {
                "status": outcome_status,
                "settlement_ref": None,
                "memory_keys": [],
            },
            "l1_checks": [],
            "budget_controller": {
                "policy": self.policy_version,
                "decisions": [],
                "mandatory": ["verification"],
                "note": self.stopping_reason,
            },
            "outcome": outcome_obj,
            "authority_created": False,
            "execution_authority": "none",
        }
        projected = {"receipt_id": cortex_digest(body), **body}
        validate_cortex(projected, "cortex-receipt")
        _check_receipt_canary(projected, private_secrets=private_secrets, context="CognitiveReceipt.to_cortex_v02")
        return projected


_RECEIPT_CANARY_HOOK: Callable[[Any], None] | None = None


def set_receipt_canary_hook(hook: Callable[[Any], None] | None) -> None:
    """Register an optional blocking canary tripwire for ``CognitiveReceipt`` exports (2A-Sealed-Tripwire)."""
    global _RECEIPT_CANARY_HOOK
    _RECEIPT_CANARY_HOOK = hook


def get_receipt_canary_hook() -> Callable[[Any], None] | None:
    """Return the currently registered receipt canary hook, if any."""
    return _RECEIPT_CANARY_HOOK


def install_receipt_canary_hook(
    secrets_provider: Callable[[], Iterable[str]] | Iterable[str],
    *,
    context: str = "CognitiveReceipt",
    include_delimiter_tokens: bool = False,
) -> Callable[[Any], None]:
    """Wire ``epistemic_tom.assert_no_private_leak`` into ``CognitiveReceipt`` serialization/export."""
    source: Callable[[], Iterable[str]] | tuple[str, ...] = (
        secrets_provider if callable(secrets_provider) else tuple(secrets_provider)
    )

    def _hook(payload: Any) -> None:
        from greg.cognition.epistemic_tom import assert_no_private_leak

        secrets_iter = source() if callable(source) else source
        assert_no_private_leak(
            payload,
            secrets_iter,
            context=context,
            include_delimiter_tokens=include_delimiter_tokens,
        )

    set_receipt_canary_hook(_hook)
    return _hook


def _check_receipt_canary(
    payload: dict,
    *,
    private_secrets: Iterable[str] = (),
    context: str = "CognitiveReceipt",
) -> None:
    secrets_tuple = tuple(private_secrets)
    if secrets_tuple:
        from greg.cognition.epistemic_tom import assert_no_private_leak

        assert_no_private_leak(payload, secrets_tuple, context=context)
    if _RECEIPT_CANARY_HOOK is not None:
        _RECEIPT_CANARY_HOOK(payload)

