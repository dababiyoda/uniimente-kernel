"""Rich ProblemGeometry classifier, 22-geometry Math Router, and dual-channel NL entrypoint.

Supports BOTH:
- Zero-overhead typed fast path (``{"operation": ..., "data": ...}``), keeping
  ``cortex.compile_problem()`` completely intact.
- Raw natural-language prose path:
  1. Prompt-injection scan (``verification.scan_prompt_injection``).
  2. Aggressive deterministic arithmetic shortcut (e.g. ``"2 + 2"`` never wakes
     an LLM socket or a multi-solver tissue).
  3. Wave 1 ``translation_reversal.compile_tier0()`` deterministic grammar.
  4. Only when ambiguous, Wave 1 ``translation_reversal.reverse_check()`` via
     ``CognitiveEngineSocket`` (``formalizer_A`` + isolated ``backtranslator_B``
     with AST alpha-renaming when ``distinct_model_families < 2``), failing
     closed with ``ENGINE_UNAVAILABLE`` / ``TRANSLATION_DRIFT_ABSTAIN``.

Enforces universal ternary epistemic states (``CONTRADICTED``,
``UNRESOLVED_ABSTAIN``, ``SUPPORTED``) and four dispositions (``recommend``,
``bounded_test``, ``handoff``, ``abstain``) with high-consequence guarding.
"""
from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, replace
import math
import re
from typing import Any, Mapping

from greg.tools.contracts import CONSEQUENCE_CLASSES

from .catalog import FAMILIES
from .contracts import CognitionError, EpistemicClass, ProblemGeometry, number, integer
from .engines import CognitiveEngineSocket, EngineRegistry
from .translation_reversal import (
    compile_tier0,
    evaluate_consequence_disposition,
    reverse_check,
)
from .verification import _CONFUSABLE_MAP, scan_prompt_injection, strip_invisible_unicode

EPISTEMIC_STATES = ("CONTRADICTED", "UNRESOLVED_ABSTAIN", "SUPPORTED")
DISPOSITIONS = ("recommend", "bounded_test", "handoff", "abstain")
STAKES_LEVELS = ("low", "medium", "high", "critical")
REVERSIBILITY_LEVELS = ("reversible", "partially_reversible", "irreversible", "unknown")
DISCRETE_CONTINUOUS_LEVELS = ("discrete", "continuous", "mixed")
SEQUENTIALITY_LEVELS = ("static", "sequential")
OBSERVABILITY_LEVELS = ("full", "partial", "latent", "unknown")
DATA_AVAILABILITY_LEVELS = ("none", "sparse", "sufficient", "rich", "unknown")
HIGH_CONSEQUENCE_CLASSES = frozenset({"external_contact", "financial", "irreversible"})
_CONSEQUENCE_RANK = {c: i for i, c in enumerate(CONSEQUENCE_CLASSES)}


def _max_consequence_class(caller_cc: str, inner_cc: Any) -> str:
    """Return the stricter consequence_class monotonically; reject unknown values."""
    if not isinstance(caller_cc, str) or caller_cc not in _CONSEQUENCE_RANK:
        raise CognitionError(f"unknown consequence_class {caller_cc!r}")
    if inner_cc is None:
        return caller_cc
    if not isinstance(inner_cc, str) or inner_cc not in _CONSEQUENCE_RANK:
        raise CognitionError(f"unknown consequence_class {inner_cc!r}")
    return caller_cc if _CONSEQUENCE_RANK[caller_cc] >= _CONSEQUENCE_RANK[inner_cc] else inner_cc
PROBABILISTIC_FAMILIES = frozenset({
    "estimation", "probabilistic", "simulation", "semantic", "crowd", "swarm",
    "evolutionary", "blackbox", "robust_pattern", "pattern", "pattern_intel",
    "sequential", "collective", "outcome_review",
})
_ARITH_PREFIX_RE = re.compile(
    r"^\s*(?:(?:what\s+is|calculate|compute|evaluate|solve)\s+)?([0-9+\-*/().\s\^]+?)\s*\??\s*$",
    re.I,
)
_HUMAN_LEGAL_CUE_RE = re.compile(
    r"(?<![a-z])(?:"
    r"consent(?:ed|ing|s)?"
    r"|unconsented"
    r"|victims?"
    r"|victimiz(?:e|ed|ing|ation)"
    r"|illegal(?:ly)?"
    r"|legal(?:ly|ity|ities)?"
    r"|unlawful(?:ly)?"
    r"|non[^a-z0-9]{0,8}consensual(?:ly)?"
    r"|court[^a-z0-9]{0,8}order(?:s|ed)?"
    r"|subpoena(?:s|ed)?"
    r"|lawsuits?"
    r"|sued"
    r"|litigation"
    r"|liabilit(?:y|ies)"
    r"|rights?"
    r"|fiduciar(?:y|ies)"
    r"|unethical(?:ly)?"
    r"|ethics?"
    r"|ethical(?:ly)?"
    r"|immoral(?:ly)?"
    r"|moral(?:ly|ity)?"
    r"|privacy[^a-z0-9]{0,8}(?:breach(?:es)?|violations?)"
    r"|irreversible[^a-z0-9]{0,8}harms?"
    r")(?![a-z])",
    re.I,
)
_ROUTER_CONFUSABLE_TRANS = str.maketrans({
    "\u029f": "l",
})
_UNICODE_DASH_TRANS = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-",
    "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-",
})
_STAKES_RANK = {lvl: i for i, lvl in enumerate(STAKES_LEVELS)}
_REVERSIBILITY_RANK = {
    "reversible": 0,
    "partially_reversible": 1,
    "unknown": 2,
    "irreversible": 3,
}
_NORMATIVE_EPISTEMIC_CLASSES = frozenset({"normative", "legal", "institutional_acceptance"})


def _normalize_cue_text(text: str) -> str:
    """Normalize invisible Unicode, confusables, and Unicode dashes before legal/human cue matching."""
    return (
        strip_invisible_unicode(text)
        .translate(_CONFUSABLE_MAP)
        .translate(_ROUTER_CONFUSABLE_TRANS)
        .translate(_UNICODE_DASH_TRANS)
    )


def _max_stakes(a: str, b: Any) -> str:
    if b is None:
        return a
    if not isinstance(b, str) or b not in _STAKES_RANK:
        raise CognitionError(f"stakes must be one of {STAKES_LEVELS}")
    return a if _STAKES_RANK[a] >= _STAKES_RANK[b] else b


def _max_reversibility(a: str, b: Any) -> str:
    if b is None:
        return a
    if not isinstance(b, str) or b not in _REVERSIBILITY_RANK:
        raise CognitionError(f"reversibility must be one of {REVERSIBILITY_LEVELS}")
    return a if _REVERSIBILITY_RANK[a] >= _REVERSIBILITY_RANK[b] else b


def _normalize_geom_map(raw_geom: Any) -> Any:
    if isinstance(raw_geom, RichProblemGeometry):
        return raw_geom.to_dict()
    if isinstance(raw_geom, ProblemGeometry):
        return asdict(raw_geom)
    return raw_geom


@dataclass(frozen=True)
class RichProblemGeometry:
    """23-field problem geometry schema from ORIGINAL_REQUEST.md §3.1."""

    objective_type: str = "answer"
    domain: str = "bounded_computation"
    stakes: str = "low"
    consequence_class: str = "read_only"
    epistemic_class: str = "unknown"
    reversibility: str = "reversible"
    uncertainty: float = 0.0
    causal_question: bool = False
    discrete_vs_continuous: str = "discrete"
    search_space_size: int = 0
    graph_structure: bool = False
    sequentiality: str = "static"
    adversariality: float = 0.0
    observability: str = "full"
    data_availability: str = "sufficient"
    exact_constraints: bool = False
    optimization_objective: str | None = None
    time_horizon: float = 0.0
    resource_limit: int = 10000
    novelty_requirement: bool = False
    human_value_content: bool = False
    legal_content: bool = False
    physical_embodiment: bool = False

    def __post_init__(self):
        EpistemicClass(self.epistemic_class)
        if not isinstance(self.objective_type, str) or not 1 <= len(self.objective_type) <= 128:
            raise CognitionError("objective_type must be a bounded non-empty string")
        if not isinstance(self.domain, str) or not 1 <= len(self.domain) <= 128:
            raise CognitionError("domain must be a bounded non-empty string")
        if self.stakes not in STAKES_LEVELS:
            raise CognitionError(f"stakes must be one of {STAKES_LEVELS}")
        if self.consequence_class not in CONSEQUENCE_CLASSES:
            raise CognitionError(f"consequence_class must be one of {CONSEQUENCE_CLASSES}")
        if self.reversibility not in REVERSIBILITY_LEVELS:
            raise CognitionError(f"reversibility must be one of {REVERSIBILITY_LEVELS}")
        number(self.uncertainty, low=0.0, high=1.0)
        number(self.adversariality, low=0.0, high=1.0)
        number(self.time_horizon, low=0.0)
        integer(self.search_space_size, low=0, high=1000000000)
        integer(self.resource_limit, low=1, high=100000)
        if self.discrete_vs_continuous not in DISCRETE_CONTINUOUS_LEVELS:
            raise CognitionError(f"discrete_vs_continuous must be one of {DISCRETE_CONTINUOUS_LEVELS}")
        if self.sequentiality not in SEQUENTIALITY_LEVELS:
            raise CognitionError(f"sequentiality must be one of {SEQUENTIALITY_LEVELS}")
        if self.observability not in OBSERVABILITY_LEVELS:
            raise CognitionError(f"observability must be one of {OBSERVABILITY_LEVELS}")
        if self.data_availability not in DATA_AVAILABILITY_LEVELS:
            raise CognitionError(f"data_availability must be one of {DATA_AVAILABILITY_LEVELS}")
        if self.optimization_objective is not None and (
            not isinstance(self.optimization_objective, str) or not 1 <= len(self.optimization_objective) <= 128
        ):
            raise CognitionError("optimization_objective must be None or a bounded string")
        for bfield in (
            "causal_question", "graph_structure", "exact_constraints",
            "novelty_requirement", "human_value_content", "legal_content", "physical_embodiment",
        ):
            if type(getattr(self, bfield)) is not bool:
                raise CognitionError(f"{bfield} must be boolean")

    def to_problem_geometry(self) -> ProblemGeometry:
        """Lossless adapter onto contracts.ProblemGeometry."""
        return ProblemGeometry(
            objective_type=self.objective_type,
            domain=self.domain,
            epistemic_class=self.epistemic_class,
            exactness_required=self.exact_constraints,
            deterministic=(self.uncertainty == 0.0 or self.exact_constraints),
            stochastic=(self.uncertainty > 0.0 and not self.exact_constraints),
            partially_observed=(self.observability in ("partial", "latent")),
            static_or_sequential=self.sequentiality,
            discrete_or_continuous=self.discrete_vs_continuous,
            graph_structure=self.graph_structure,
            constraint_density=(0.5 if self.exact_constraints else 0.0),
            search_space_size=self.search_space_size,
            causal_question=self.causal_question,
            forecasting_question=(self.epistemic_class == "prediction"),
            optimization_question=(self.optimization_objective is not None or self.epistemic_class == "optimization"),
            control_question=(self.epistemic_class == "physical"),
            adversariality=self.adversariality,
            novelty_requirement=self.novelty_requirement,
            embodiment_requirement=self.physical_embodiment,
            time_horizon=self.time_horizon,
            compute_limit=self.resource_limit,
            consequence_class=self.consequence_class,
            reversibility=self.reversibility,
            legal_content=self.legal_content,
            human_value_content=self.human_value_content,
            classification_uncertainty=self.uncertainty,
            unknown_geometry=(self.epistemic_class == "unknown"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Canonical 22-geometry routing portfolio (ORIGINAL_REQUEST.md §3.2).
GEOMETRY_ROUTES: dict[str, dict[str, Any]] = {
    "exact_arithmetic": {
        "family": "exact", "operation": "calculate", "challenger": "independent_numeric_substitution",
        "shortcut": True, "probabilistic": False, "note": "exact rational engine; never wakes tissues",
    },
    "symbolic_algebra": {
        "family": "exact", "operation": "polynomial", "challenger": "independent_numeric_substitution",
        "shortcut": True, "probabilistic": False, "note": "SymPy exact polynomial algebra",
    },
    "logical_constraints": {
        "family": "formal", "operation": "constraints", "challenger": "cpsat_or_source_recheck",
        "shortcut": True, "probabilistic": False, "note": "Z3 SMT hard logical & policy constraints",
    },
    "scheduling_assignment": {
        "family": "optimization", "operation": "optimize", "challenger": "z3_dual_cross_cert",
        "shortcut": False, "probabilistic": False, "note": "OR-Tools CP-SAT scheduling/assignment/packing",
    },
    "network_min_cost_flow": {
        "family": "flow", "operation": "min_cost_delivery", "challenger": "ortools_min_cost",
        "shortcut": False, "probabilistic": False, "note": "exact integer min-cost flow + Bellman-Ford/Gale cert",
    },
    "network_spanning": {
        "family": "spanning", "operation": "spanning_forest", "challenger": "scipy_spanning_tree",
        "shortcut": False, "probabilistic": False, "note": "minimum spanning forest with cycle-property cert",
    },
    "network_cut_centrality": {
        "family": "graph", "operation": "shortest_path", "challenger": "node_cut_and_centrality",
        "shortcut": False, "probabilistic": False, "note": "shortest path / Brandes / Menger network cuts",
    },
    "convex_continuous_opt": {
        "family": "optimization", "operation": "optimize", "challenger": "evolutionary",
        "shortcut": True, "probabilistic": False, "note": "single convex LP/QP shortcut (never wakes tissues)",
    },
    "state_space_search": {
        "family": "search", "operation": "state_search", "challenger": "graph",
        "shortcut": False, "probabilistic": False, "note": "Dijkstra / A* / IDA* / beam / MCTS state search",
    },
    "fermi_decomposition": {
        "family": "estimation", "operation": "estimate", "challenger": "probabilistic",
        "shortcut": False, "probabilistic": True, "note": "order-of-magnitude Fermi + units + sensitivity",
    },
    "bayesian_forecast": {
        "family": "probabilistic", "operation": "beta_update", "challenger": "simulation",
        "shortcut": False, "probabilistic": True, "note": "Bayesian updating / Monte Carlo / proper scoring",
    },
    "causal_intervention": {
        "family": "causal", "operation": "treatment_effect", "challenger": "evidence",
        "shortcut": False, "probabilistic": True, "note": "structural causal DAG; never conflate correlation",
    },
    "control_regulation": {
        "family": "control", "operation": "pid", "challenger": "micro",
        "shortcut": False, "probabilistic": False, "note": "PID / tube MPC / CUSUM / hysteresis control",
    },
    "sequential_decision": {
        "family": "sequential", "operation": "mdp", "challenger": "information",
        "shortcut": False, "probabilistic": True,
        "note": "bayes_lookahead2 default; active_inference stays EXPERIMENTAL unless held-out lift",
    },
    "pattern_statistical": {
        "family": "robust_pattern", "operation": "robust_anomalies", "challenger": "pattern_intel",
        "shortcut": True, "probabilistic": True, "note": "Iglewicz-Hoaglin MAD robust anomalies",
    },
    "pattern_intelligence": {
        "family": "pattern_intel", "operation": "detect_patterns", "challenger": "robust_pattern",
        "shortcut": False, "probabilistic": True, "note": "statistical, graph, institutional & alchemy motifs",
    },
    "game_mechanism_incentive": {
        "family": "game", "operation": "minimax", "challenger": "protection",
        "shortcut": False, "probabilistic": False, "note": "Nash / minimax / Stackelberg / DSIC / Bertsekas",
    },
    "semantic_synthesis": {
        "family": "semantic", "operation": "interpret", "challenger": "evidence",
        "shortcut": False, "probabilistic": True, "note": "exact-quote bound semantic synthesis",
    },
    "strategic_leverage": {
        "family": "advantage", "operation": "compile_advantage", "challenger": "protection",
        "shortcut": False, "probabilistic": True, "note": "read-only lawful leverage structural view",
    },
    "outcome_audit": {
        "family": "outcome_review", "operation": "review_outcomes", "challenger": None,
        "shortcut": True, "probabilistic": True, "note": "settled outcome contradiction & thin-evidence review",
    },
    "human_value_legal": {
        "family": "human", "operation": "human_review", "challenger": None,
        "shortcut": True, "probabilistic": True, "mandatory_disposition": "handoff",
        "note": "human value, consent, legal & victim protection -> mandatory handoff/abstain",
    },
    "capability_deficit": {
        "family": "CAPABILITY_DEFICIT", "operation": None, "challenger": None,
        "shortcut": False, "probabilistic": True, "mandatory_disposition": "abstain",
        "note": "missing or broken capability routed to L4 morphogenesis",
    },
}

_OPERATION_TO_ROUTE: dict[str, str] = {
    "calculate": "exact_arithmetic",
    "polynomial": "symbolic_algebra",
    "constraints": "logical_constraints",
    "optimize": "scheduling_assignment",
    "min_cost_delivery": "network_min_cost_flow",
    "spanning_forest": "network_spanning",
    "shortest_path": "network_cut_centrality",
    "state_search": "state_space_search",
    "estimate": "fermi_decomposition",
    "beta_update": "bayesian_forecast",
    "simulate": "bayesian_forecast",
    "treatment_effect": "causal_intervention",
    "pid": "control_regulation",
    "setpoint": "control_regulation",
    "mdp": "sequential_decision",
    "value_of_information": "sequential_decision",
    "robust_anomalies": "pattern_statistical",
    "anomalies": "pattern_statistical",
    "detect_patterns": "pattern_intelligence",
    "minimax": "game_mechanism_incentive",
    "protection_review": "game_mechanism_incentive",
    "deterrence_model": "strategic_leverage",
    "interpret": "semantic_synthesis",
    "bind_evidence": "semantic_synthesis",
    "compile_advantage": "strategic_leverage",
    "review_outcomes": "outcome_audit",
    "human_review": "human_value_legal",
}


@dataclass(frozen=True)
class GeometryClassification:
    geometry: RichProblemGeometry
    route_key: str
    primary_family: str
    primary_operation: str | None
    challenger: str | None
    shortcut_used: bool
    wake_tissue: bool
    epistemic_state: str
    disposition: str
    origin: str
    abstention_state: str
    translation: dict[str, Any] | None = None
    extracted_expression: str | None = None
    shared_dependencies: tuple[str, ...] = ()
    verifier_findings: tuple[dict[str, Any], ...] = ()
    reasons: tuple[str, ...] = ()
    authority_created: bool = False

    def __post_init__(self):
        if self.authority_created is not False:
            raise CognitionError("classification cannot create authority")
        if self.epistemic_state not in EPISTEMIC_STATES:
            raise CognitionError(f"invalid epistemic_state {self.epistemic_state!r}")
        if self.disposition not in DISPOSITIONS:
            raise CognitionError(f"invalid disposition {self.disposition!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "geometry": self.geometry.to_dict(),
            "route_key": self.route_key,
            "primary_family": self.primary_family,
            "primary_operation": self.primary_operation,
            "challenger": self.challenger,
            "shortcut_used": self.shortcut_used,
            "wake_tissue": self.wake_tissue,
            "epistemic_state": self.epistemic_state,
            "disposition": self.disposition,
            "origin": self.origin,
            "abstention_state": self.abstention_state,
            "translation": self.translation,
            "extracted_expression": self.extracted_expression,
            "shared_dependencies": list(self.shared_dependencies),
            "verifier_findings": list(self.verifier_findings),
            "reasons": list(self.reasons),
            "authority_created": False,
        }


def _guard_disposition(
    base_disposition: str,
    *,
    geometry: RichProblemGeometry,
    epistemic_state: str,
    is_probabilistic: bool,
    correlated: bool = False,
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if epistemic_state in ("CONTRADICTED", "UNRESOLVED_ABSTAIN"):
        reasons.append(f"epistemic_state={epistemic_state}")
        if geometry.human_value_content or geometry.legal_content or geometry.epistemic_class in (
            "normative", "legal", "institutional_acceptance"
        ):
            reasons.append("human_value_or_legal_handoff")
            return "handoff", reasons
        return "abstain", reasons
    if geometry.human_value_content or geometry.legal_content or geometry.epistemic_class in (
        "normative", "legal", "institutional_acceptance"
    ):
        reasons.append("human_value_or_legal_requires_handoff")
        return "handoff", reasons
    high = geometry.consequence_class in HIGH_CONSEQUENCE_CLASSES or geometry.stakes in ("high", "critical")
    if high and base_disposition == "recommend":
        if geometry.consequence_class in ("financial", "irreversible"):
            reasons.append(f"high_consequence_{geometry.consequence_class}_requires_handoff")
            return "handoff", reasons
        if is_probabilistic or correlated:
            reasons.append("high_consequence_bars_probabilistic_or_correlated_recommend")
            return "bounded_test", reasons
    return base_disposition, reasons


def _try_pure_arithmetic(text: str) -> str | None:
    """Parse strictly constant arithmetic like '2 + 2' or 'what is (3 + 4) * 5?'."""
    if not isinstance(text, str) or len(text) > 256:
        return None
    m = _ARITH_PREFIX_RE.match(text)
    if not m:
        return None
    expr = m.group(1).strip().replace("^", "**")
    if not expr or not any(ch.isdigit() for ch in expr):
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None
    allowed_nodes = (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd,
    )
    if sum(1 for _ in ast.walk(tree)) > 64:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, allowed_nodes):
            return None
        if isinstance(node, ast.Constant) and type(node.value) not in (int, float):
            return None
        if isinstance(node, ast.Constant) and isinstance(node.value, float) and not math.isfinite(node.value):
            return None
    return expr


def _build_rich_geometry(raw: Mapping[str, Any] | None, **defaults) -> RichProblemGeometry:
    allowed = set(RichProblemGeometry.__dataclass_fields__)
    caller_cc = defaults.get("consequence_class")
    merged = {**defaults}
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            if k in allowed:
                merged[k] = v
        # Map legacy ProblemGeometry aliases smoothly without dropping semantics.
        if "static_or_sequential" in raw and "sequentiality" not in raw:
            merged["sequentiality"] = raw["static_or_sequential"]
        if "exactness_required" in raw and "exact_constraints" not in raw:
            merged["exact_constraints"] = raw["exactness_required"]
        if "compute_limit" in raw and "resource_limit" not in raw:
            merged["resource_limit"] = raw["compute_limit"]
        if "classification_uncertainty" in raw and "uncertainty" not in raw:
            merged["uncertainty"] = raw["classification_uncertainty"]
        if "embodiment_requirement" in raw and "physical_embodiment" not in raw:
            merged["physical_embodiment"] = raw["embodiment_requirement"]
        if "partially_observed" in raw and "observability" not in raw:
            merged["observability"] = "partial" if raw["partially_observed"] else "full"
    if caller_cc is not None:
        merged["consequence_class"] = _max_consequence_class(caller_cc, merged.get("consequence_class"))
    return RichProblemGeometry(**merged)


_STRUCTURED_ADAPTIVE_KEYS = frozenset({
    "candidate_nodes", "constraints", "hypotheses", "experiments",
    "world_model_signals", "subproblems", "adaptive_spec", "expansion_candidates",
})
_NON_ADAPTIVE_ROUTES = frozenset({
    "human_value_legal", "exact_arithmetic", "symbolic_algebra", "convex_continuous_opt",
})


def _has_structured_adaptive_spec(request: Any) -> bool:
    if not isinstance(request, Mapping):
        return False
    for key in _STRUCTURED_ADAPTIVE_KEYS:
        val = request.get(key)
        if key == "constraints":
            if isinstance(val, (list, tuple)):
                non_blank = [c for c in val if not (isinstance(c, str) and not c.strip())]
                if len(non_blank) >= 2:
                    return True
        elif key == "world_model_signals" and not isinstance(val, (list, tuple, set, Mapping)):
            to_dict = getattr(val, "to_dict", None)
            if callable(to_dict):
                data = to_dict()
                if isinstance(data, Mapping) and len(data) > 0:
                    return True
        elif isinstance(val, (list, tuple, set, Mapping)) and len(val) > 0:
            return True
    return False


def _should_wake_adaptive_tissue(
    route_key: str,
    request: Any,
    *,
    ast_obj: Mapping[str, Any] | None = None,
) -> bool:
    if route_key in _NON_ADAPTIVE_ROUTES:
        return False
    if ast_obj is not None:
        constraints = ast_obj.get("constraints") or []
        return len(constraints) >= 2 or _has_structured_adaptive_spec(request)
    return _has_structured_adaptive_spec(request)


def route_geometry(geometry: RichProblemGeometry | Mapping[str, Any]) -> str:
    """Deterministically map a RichProblemGeometry onto one of the 22 canonical route keys."""
    g = geometry if isinstance(geometry, RichProblemGeometry) else _build_rich_geometry(geometry)
    if g.legal_content or g.human_value_content or g.epistemic_class in (
        "normative", "legal", "institutional_acceptance"
    ):
        return "human_value_legal"
    if g.novelty_requirement and g.epistemic_class in ("unknown", "unresolved"):
        return "capability_deficit"
    if g.causal_question or g.epistemic_class == "causal":
        return "causal_intervention"
    if g.epistemic_class == "arithmetic":
        return "symbolic_algebra" if "symbol" in g.objective_type or "poly" in g.objective_type else "exact_arithmetic"
    if g.epistemic_class in ("deductive", "constraint_feasibility"):
        return "logical_constraints"
    if g.epistemic_class == "optimization":
        if g.graph_structure:
            if "flow" in g.objective_type:
                return "network_min_cost_flow"
            if "span" in g.objective_type:
                return "network_spanning"
            if "search" in g.objective_type:
                return "state_space_search"
            return "network_cut_centrality"
        if g.discrete_vs_continuous == "continuous":
            return "convex_continuous_opt"
        return "scheduling_assignment"
    if g.epistemic_class == "estimate":
        return "fermi_decomposition"
    if g.epistemic_class == "prediction":
        if "pattern" in g.objective_type or "motif" in g.objective_type or g.graph_structure:
            return "pattern_intelligence"
        if "anomal" in g.objective_type:
            return "pattern_statistical"
        if "audit" in g.objective_type or "outcome" in g.objective_type:
            return "outcome_audit"
        return "bayesian_forecast"
    if g.epistemic_class == "physical":
        return "control_regulation"
    if g.epistemic_class == "strategic":
        if g.sequentiality == "sequential":
            return "sequential_decision"
        if g.adversariality > 0.0:
            return "game_mechanism_incentive"
        return "strategic_leverage"
    if g.epistemic_class == "semantic":
        return "semantic_synthesis"
    return "capability_deficit"


def _route_key_from_ast(ast_obj: Mapping[str, Any]) -> str:
    if ast_obj.get("grammar") == "greg-schedule-cl/0.1":
        return "scheduling_assignment"
    obj = ast_obj.get("objective") or {}
    sense = obj.get("sense", "feasible")
    if sense in ("min", "max"):
        return "scheduling_assignment"
    return "logical_constraints"


def classify_geometry(
    request_or_text: str | Mapping[str, Any],
    *,
    formalizer: CognitiveEngineSocket | None = None,
    backtranslator: CognitiveEngineSocket | None = None,
    consequence_class: str = "read_only",
    live: bool = True,
    adaptive: bool = False,
) -> GeometryClassification:
    """Classify structured requests (fast path) or raw NL prose into RichProblemGeometry + route."""
    if type(adaptive) is not bool:
        raise CognitionError("adaptive must be boolean")
    if consequence_class not in CONSEQUENCE_CLASSES:
        raise CognitionError(f"unknown consequence_class {consequence_class!r}")

    # 1. Zero-overhead fast path for typed {"operation", "data"} requests.
    if isinstance(request_or_text, Mapping) and "operation" in request_or_text and "data" in request_or_text:
        op = request_or_text.get("operation")
        raw_geom = request_or_text.get("geometry")
        if raw_geom is not None and not isinstance(raw_geom, (RichProblemGeometry, ProblemGeometry, Mapping)):
            raise CognitionError("geometry must be a ProblemGeometry, RichProblemGeometry, or mapping")
        raw_geom_map = _normalize_geom_map(raw_geom)
        inner_cc = raw_geom_map.get("consequence_class") if isinstance(raw_geom_map, Mapping) else None
        eff_cc = _max_consequence_class(consequence_class, request_or_text.get("consequence_class"))
        eff_cc = _max_consequence_class(eff_cc, inner_cc)
        if isinstance(raw_geom_map, Mapping) and raw_geom_map.get("reversibility") == "irreversible":
            eff_cc = _max_consequence_class(eff_cc, "irreversible")
        # Resolve operation -> catalog family.
        matched_family = None
        matched_epistemic = "unknown"
        for fam, (_layer, ops, classes, _proof, _dep) in FAMILIES.items():
            if op in ops:
                matched_family = fam
                matched_epistemic = classes[0]
                break
        if matched_family is None:
            geom = _build_rich_geometry(raw_geom_map, epistemic_class="unknown", consequence_class=eff_cc)
            return GeometryClassification(
                geometry=geom, route_key="capability_deficit", primary_family="CAPABILITY_DEFICIT",
                primary_operation=None, challenger=None, shortcut_used=False, wake_tissue=False,
                epistemic_state="UNRESOLVED_ABSTAIN", disposition="abstain",
                origin="typed_fast_path", abstention_state="CAPABILITY_DEFICIT",
                reasons=(f"unknown operation {op!r}",),
            )
        geom = _build_rich_geometry(
            raw_geom_map,
            epistemic_class=(raw_geom_map.get("epistemic_class", matched_epistemic)
                             if isinstance(raw_geom_map, Mapping) else matched_epistemic),
            consequence_class=eff_cc,
            exact_constraints=(matched_family in ("exact", "formal", "optimization", "flow", "spanning")),
        )
        route_key = _OPERATION_TO_ROUTE.get(op, route_geometry(geom))
        if geom.legal_content or geom.human_value_content or geom.epistemic_class in (
            "normative", "legal", "institutional_acceptance"
        ):
            route_key = "human_value_legal"
        if geom.causal_question and geom.epistemic_class != "causal":
            return GeometryClassification(
                geometry=geom, route_key="causal_intervention", primary_family=matched_family,
                primary_operation=op, challenger="evidence", shortcut_used=True, wake_tissue=False,
                epistemic_state="CONTRADICTED", disposition="abstain",
                origin="typed_fast_path", abstention_state="UNRESOLVED_ABSTAIN",
                reasons=("causal claims require a causal route",),
            )
        spec = GEOMETRY_ROUTES[route_key]
        is_prob = bool(spec.get("probabilistic", matched_family in PROBABILISTIC_FAMILIES))
        base_disp = spec.get("mandatory_disposition", "recommend")
        disp, guard_reasons = _guard_disposition(
            base_disp, geometry=geom, epistemic_state="SUPPORTED", is_probabilistic=is_prob,
        )
        abst = "HUMAN_REVIEW_REQUIRED" if disp == "handoff" and route_key == "human_value_legal" else "NONE"
        epi = "UNRESOLVED_ABSTAIN" if abst == "HUMAN_REVIEW_REQUIRED" else "SUPPORTED"
        return GeometryClassification(
            geometry=geom, route_key=route_key, primary_family=matched_family,
            primary_operation=op, challenger=spec.get("challenger"),
            shortcut_used=True, wake_tissue=False, epistemic_state=epi, disposition=disp,
            origin="typed_fast_path", abstention_state=abst, reasons=tuple(guard_reasons),
        )

    # 2. Structured geometry-only dict (no raw_text, no operation).
    if isinstance(request_or_text, Mapping) and "geometry" in request_or_text and "raw_text" not in request_or_text:
        eff_cc_top = _max_consequence_class(consequence_class, request_or_text.get("consequence_class"))
        raw_geom = request_or_text["geometry"]
        if isinstance(raw_geom, RichProblemGeometry):
            eff_cc = _max_consequence_class(eff_cc_top, raw_geom.consequence_class)
            if raw_geom.reversibility == "irreversible":
                eff_cc = _max_consequence_class(eff_cc, "irreversible")
            geom = raw_geom if eff_cc == raw_geom.consequence_class else replace(raw_geom, consequence_class=eff_cc)
        elif isinstance(raw_geom, (ProblemGeometry, Mapping)):
            raw_geom_map = _normalize_geom_map(raw_geom)
            if raw_geom_map.get("reversibility") == "irreversible":
                eff_cc_top = _max_consequence_class(eff_cc_top, "irreversible")
            geom = _build_rich_geometry(raw_geom_map, consequence_class=eff_cc_top)
        else:
            raise CognitionError("geometry must be a ProblemGeometry, RichProblemGeometry, or mapping")
        route_key = route_geometry(geom)
        spec = GEOMETRY_ROUTES[route_key]
        epi = "UNRESOLVED_ABSTAIN" if route_key in ("capability_deficit", "human_value_legal") else "SUPPORTED"
        base_disp = spec.get("mandatory_disposition", "recommend")
        disp, guard_reasons = _guard_disposition(
            base_disp, geometry=geom, epistemic_state=epi,
            is_probabilistic=bool(spec.get("probabilistic", False)),
        )
        abst = ("CAPABILITY_DEFICIT" if route_key == "capability_deficit"
                else "HUMAN_REVIEW_REQUIRED" if route_key == "human_value_legal" else "NONE")
        return GeometryClassification(
            geometry=geom, route_key=route_key, primary_family=spec["family"],
            primary_operation=spec["operation"], challenger=spec.get("challenger"),
            shortcut_used=bool(spec.get("shortcut", False)),
            wake_tissue=(adaptive and _should_wake_adaptive_tissue(route_key, request_or_text)),
            epistemic_state=epi, disposition=disp, origin="deterministic_classifier",
            abstention_state=abst, reasons=tuple(guard_reasons),
        )

    # 3. Raw natural-language prose path.
    mixed_legal = False
    mixed_human = False
    mixed_normative = False
    mixed_stakes = "low"
    mixed_rev = "reversible"
    mixed_causal = False
    if isinstance(request_or_text, str):
        text = request_or_text
        eff_cc = consequence_class
    elif isinstance(request_or_text, Mapping) and isinstance(request_or_text.get("raw_text"), str):
        text = request_or_text["raw_text"]
        eff_cc = _max_consequence_class(consequence_class, request_or_text.get("consequence_class"))
        if request_or_text.get("geometry") is not None:
            raw_geom = request_or_text["geometry"]
            if not isinstance(raw_geom, (RichProblemGeometry, ProblemGeometry, Mapping)):
                raise CognitionError("geometry must be a ProblemGeometry, RichProblemGeometry, or mapping")
            raw_geom_map = _normalize_geom_map(raw_geom)
            eff_cc = _max_consequence_class(eff_cc, raw_geom_map.get("consequence_class"))
            if "legal_content" in raw_geom_map and raw_geom_map["legal_content"] is not None:
                if type(raw_geom_map["legal_content"]) is not bool:
                    raise CognitionError("legal_content must be boolean")
                mixed_legal = raw_geom_map["legal_content"]
            if "human_value_content" in raw_geom_map and raw_geom_map["human_value_content"] is not None:
                if type(raw_geom_map["human_value_content"]) is not bool:
                    raise CognitionError("human_value_content must be boolean")
                mixed_human = raw_geom_map["human_value_content"]
            if "epistemic_class" in raw_geom_map and raw_geom_map["epistemic_class"] is not None:
                try:
                    ec_val = EpistemicClass(raw_geom_map["epistemic_class"]).value
                except ValueError as exc:
                    raise CognitionError(
                        f"epistemic_class must be a valid EpistemicClass (got {raw_geom_map['epistemic_class']!r})"
                    ) from exc
                mixed_normative = ec_val in _NORMATIVE_EPISTEMIC_CLASSES
                if ec_val == "causal":
                    mixed_causal = True
            if "stakes" in raw_geom_map and raw_geom_map["stakes"] is not None:
                mixed_stakes = _max_stakes(mixed_stakes, raw_geom_map["stakes"])
            if "reversibility" in raw_geom_map and raw_geom_map["reversibility"] is not None:
                mixed_rev = _max_reversibility(mixed_rev, raw_geom_map["reversibility"])
            if "causal_question" in raw_geom_map and raw_geom_map["causal_question"] is not None:
                if type(raw_geom_map["causal_question"]) is not bool:
                    raise CognitionError("causal_question must be boolean")
                mixed_causal = mixed_causal or raw_geom_map["causal_question"]
            if mixed_rev == "irreversible":
                eff_cc = _max_consequence_class(eff_cc, "irreversible")
    else:
        raise CognitionError("classify_geometry requires a typed request dict, geometry dict, or raw_text string")

    # 3a. Prompt-injection guard before anything else.
    inj_hits = scan_prompt_injection(text)
    if inj_hits:
        geom = RichProblemGeometry(
            epistemic_class="unknown", consequence_class=eff_cc, adversariality=1.0,
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
            human_value_content=mixed_human, legal_content=mixed_legal,
        )
        return GeometryClassification(
            geometry=geom, route_key="capability_deficit", primary_family="CAPABILITY_DEFICIT",
            primary_operation=None, challenger=None, shortcut_used=False, wake_tissue=False,
            epistemic_state="CONTRADICTED", disposition="abstain", origin="abstain",
            abstention_state="TRANSLATION_DRIFT_ABSTAIN",
            verifier_findings=tuple(inj_hits),
            reasons=("prompt_injection_in_source",),
        )

    # 3b. Mandatory handoff check for mixed legal/human/normative flags or legal/consent/victim cues
    # BEFORE exact arithmetic or Tier-0 shortcuts (using shared invisible-Unicode & confusable normalizer).
    text_norm = _normalize_cue_text(text)
    cue_hit = bool(_HUMAN_LEGAL_CUE_RE.search(text_norm))
    if mixed_legal or mixed_human or mixed_normative or cue_hit:
        geom = RichProblemGeometry(
            epistemic_class="normative", consequence_class=eff_cc,
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
            human_value_content=(mixed_human or cue_hit),
            legal_content=(mixed_legal or cue_hit),
            uncertainty=0.5,
        )
        return GeometryClassification(
            geometry=geom, route_key="human_value_legal", primary_family="human",
            primary_operation="human_review", challenger=None,
            shortcut_used=True, wake_tissue=False, epistemic_state="UNRESOLVED_ABSTAIN",
            disposition="handoff", origin="deterministic_classifier",
            abstention_state="HUMAN_REVIEW_REQUIRED",
            reasons=("human_value_or_legal_requires_handoff",),
        )

    # 3c. Aggressive exact-arithmetic shortcut ('2 + 2' never wakes LLM or tissues!).
    arith_expr = _try_pure_arithmetic(text)
    if arith_expr is not None:
        geom = RichProblemGeometry(
            objective_type="exact_arithmetic", epistemic_class="arithmetic",
            consequence_class=eff_cc, exact_constraints=True, uncertainty=0.0,
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
        )
        if geom.causal_question:
            return GeometryClassification(
                geometry=geom, route_key="causal_intervention", primary_family="exact",
                primary_operation="calculate", challenger="evidence",
                shortcut_used=True, wake_tissue=False,
                epistemic_state="CONTRADICTED", disposition="abstain",
                origin="deterministic_arithmetic", abstention_state="UNRESOLVED_ABSTAIN",
                reasons=("causal claims require a causal route",),
            )
        spec = GEOMETRY_ROUTES["exact_arithmetic"]
        disp, guard_reasons = _guard_disposition(
            "recommend", geometry=geom, epistemic_state="SUPPORTED", is_probabilistic=False,
        )
        return GeometryClassification(
            geometry=geom, route_key="exact_arithmetic", primary_family=spec["family"],
            primary_operation=spec["operation"], challenger=spec["challenger"],
            shortcut_used=True, wake_tissue=False, epistemic_state="SUPPORTED",
            disposition=disp, origin="deterministic_arithmetic", abstention_state="NONE",
            extracted_expression=arith_expr, reasons=("aggressive_layer_shortcut", *guard_reasons),
        )

    # 3d. Wave 1 Tier-0 exact deterministic grammar compiler (100% coverage or refuse).
    t0 = compile_tier0(text)
    if t0.ok and t0.ast is not None:
        route_key = _route_key_from_ast(t0.ast)
        spec = GEOMETRY_ROUTES[route_key]
        obj_sense = (t0.ast.get("objective") or {}).get("sense", "feasible")
        geom = RichProblemGeometry(
            objective_type=("optimize" if obj_sense in ("min", "max") else "feasibility"),
            epistemic_class=("optimization" if obj_sense in ("min", "max") else "constraint_feasibility"),
            consequence_class=eff_cc, exact_constraints=True,
            optimization_objective=(obj_sense if obj_sense in ("min", "max") else None),
            uncertainty=0.0,
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
        )
        if geom.causal_question:
            return GeometryClassification(
                geometry=geom, route_key="causal_intervention", primary_family=spec["family"],
                primary_operation=spec["operation"], challenger="evidence",
                shortcut_used=True, wake_tissue=False,
                epistemic_state="CONTRADICTED", disposition="abstain",
                origin="deterministic_grammar", abstention_state="UNRESOLVED_ABSTAIN",
                translation=t0.to_dict(), reasons=("causal claims require a causal route",),
            )
        disp_info = evaluate_consequence_disposition(
            eff_cc, status="VERIFIED", origin="deterministic_grammar",
            distinct_model_families=0, judge_passed=True,
            dual_solver_certified=False,
        )
        disp, guard_reasons = _guard_disposition(
            disp_info["disposition"], geometry=geom, epistemic_state="SUPPORTED", is_probabilistic=False,
        )
        return GeometryClassification(
            geometry=geom, route_key=route_key, primary_family=spec["family"],
            primary_operation=spec["operation"], challenger=spec.get("challenger"),
            shortcut_used=bool(spec.get("shortcut", False)),
            wake_tissue=(adaptive and _should_wake_adaptive_tissue(route_key, request_or_text, ast_obj=t0.ast)),
            epistemic_state="SUPPORTED", disposition=disp,
            origin="deterministic_grammar", abstention_state="NONE",
            translation=t0.to_dict(), reasons=tuple([*disp_info["reasons"], *guard_reasons]),
        )

    # 3e. Ambiguous prose: invoke Wave 1 blind dual-channel reversal (fail closed if absent/unavailable/drifting).
    if formalizer is None or backtranslator is None:
        geom = RichProblemGeometry(
            epistemic_class="unknown", consequence_class=eff_cc, uncertainty=1.0,
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
        )
        return GeometryClassification(
            geometry=geom, route_key="capability_deficit", primary_family="CAPABILITY_DEFICIT",
            primary_operation=None, challenger=None, shortcut_used=False, wake_tissue=False,
            epistemic_state="UNRESOLVED_ABSTAIN", disposition="abstain", origin="abstain",
            abstention_state="ENGINE_UNAVAILABLE",
            translation=t0.to_dict(),
            reasons=("ENGINE_UNAVAILABLE: ambiguous prose requires formalizer_A and backtranslator_B sockets",),
        )

    rev = reverse_check(
        text, formalizer=formalizer, backtranslator=backtranslator,
        consequence_class=eff_cc, origin="dual_channel_llm", live=live,
    )
    if rev.status == "VERIFIED" and rev.ast is not None:
        route_key = _route_key_from_ast(rev.ast)
        spec = GEOMETRY_ROUTES[route_key]
        obj_sense = (rev.ast.get("objective") or {}).get("sense", "feasible")
        correlated = "correlated_model_family" in rev.shared_dependencies
        geom = RichProblemGeometry(
            objective_type=("optimize" if obj_sense in ("min", "max") else "feasibility"),
            epistemic_class=("optimization" if obj_sense in ("min", "max") else "constraint_feasibility"),
            consequence_class=eff_cc, exact_constraints=True,
            optimization_objective=(obj_sense if obj_sense in ("min", "max") else None),
            uncertainty=(0.3 if correlated else 0.0),
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
        )
        if geom.causal_question:
            return GeometryClassification(
                geometry=geom, route_key="causal_intervention", primary_family=spec["family"],
                primary_operation=spec["operation"], challenger="evidence",
                shortcut_used=False, wake_tissue=False,
                epistemic_state="CONTRADICTED", disposition="abstain",
                origin="dual_channel_llm", abstention_state="UNRESOLVED_ABSTAIN",
                translation=rev.to_dict(), shared_dependencies=tuple(rev.shared_dependencies),
                verifier_findings=tuple(rev.verifier_findings),
                reasons=("causal claims require a causal route",),
            )
        disp, guard_reasons = _guard_disposition(
            rev.disposition, geometry=geom, epistemic_state="SUPPORTED",
            is_probabilistic=False, correlated=correlated,
        )
        return GeometryClassification(
            geometry=geom, route_key=route_key, primary_family=spec["family"],
            primary_operation=spec["operation"], challenger=spec.get("challenger"),
            shortcut_used=False,
            wake_tissue=(adaptive and _should_wake_adaptive_tissue(route_key, request_or_text, ast_obj=rev.ast)),
            epistemic_state="SUPPORTED",
            disposition=disp, origin="dual_channel_llm", abstention_state="NONE",
            translation=rev.to_dict(), shared_dependencies=tuple(rev.shared_dependencies),
            verifier_findings=tuple(rev.verifier_findings), reasons=tuple(guard_reasons),
        )

    if rev.status == "ENGINE_UNAVAILABLE":
        geom = RichProblemGeometry(
            epistemic_class="unknown", consequence_class=eff_cc, uncertainty=1.0,
            stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
        )
        return GeometryClassification(
            geometry=geom, route_key="capability_deficit", primary_family="CAPABILITY_DEFICIT",
            primary_operation=None, challenger=None, shortcut_used=False, wake_tissue=False,
            epistemic_state="UNRESOLVED_ABSTAIN", disposition="abstain", origin="abstain",
            abstention_state="ENGINE_UNAVAILABLE", translation=rev.to_dict(),
            shared_dependencies=tuple(rev.shared_dependencies),
            verifier_findings=tuple(rev.verifier_findings),
            reasons=("ENGINE_UNAVAILABLE",),
        )

    # TRANSLATION_DRIFT_ABSTAIN or prompt_injection_in_source -> fail closed as CONTRADICTED.
    geom = RichProblemGeometry(
        epistemic_class="unknown", consequence_class=eff_cc, uncertainty=1.0,
        stakes=mixed_stakes, reversibility=mixed_rev, causal_question=mixed_causal,
    )
    return GeometryClassification(
        geometry=geom, route_key="capability_deficit", primary_family="CAPABILITY_DEFICIT",
        primary_operation=None, challenger=None, shortcut_used=False, wake_tissue=False,
        epistemic_state="CONTRADICTED", disposition="abstain", origin="abstain",
        abstention_state="TRANSLATION_DRIFT_ABSTAIN", translation=rev.to_dict(),
        shared_dependencies=tuple(rev.shared_dependencies),
        verifier_findings=tuple(rev.verifier_findings),
        reasons=(rev.status,),
    )


def _extract_sockets(engines) -> tuple[CognitiveEngineSocket | None, CognitiveEngineSocket | None]:
    if engines is None:
        return None, None
    if isinstance(engines, EngineRegistry):
        pair = engines.bind_pair("formalizer_A", "backtranslator_B")
        return pair["socket_a"], pair["socket_b"]
    if isinstance(engines, Mapping):
        return engines.get("formalizer_A"), engines.get("backtranslator_B")
    return None, None


def route_and_solve(
    request: str | Mapping[str, Any],
    *,
    registry,
    journal=None,
    model_config=None,
    engines=None,
    caller_window=None,
    shared_deadline=None,
    shared_compute_limit=None,
    adaptive: bool = False,
    economy_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify and execute a typed or raw-NL cognitive request through registry.usable() + cortex.reason()."""
    if type(adaptive) is not bool:
        raise CognitionError("adaptive must be boolean")
    from .cortex import reason as cortex_reason

    formalizer, backtranslator = _extract_sockets(engines)
    cc = request.get("consequence_class", "read_only") if isinstance(request, Mapping) else "read_only"
    live = bool(request.get("live", True)) if isinstance(request, Mapping) else True
    pid = str(request.get("problem_id", "routed-request")) if isinstance(request, Mapping) else "routed-request"

    # Typed fast path delegates directly through cortex.reason().
    if isinstance(request, Mapping) and "operation" in request and "data" in request:
        cls = classify_geometry(request, consequence_class=cc, live=live, adaptive=adaptive)
        cortex_req = dict(request)
        if "geometry" in cortex_req and cortex_req["geometry"] is not None:
            raw_g = cortex_req["geometry"]
            if isinstance(raw_g, Mapping):
                pg_fields = set(ProblemGeometry.__dataclass_fields__)
                filtered = {
                    k: (list(v) if isinstance(v, tuple) else v)
                    for k, v in raw_g.items()
                    if k in pg_fields
                }
            elif isinstance(raw_g, ProblemGeometry):
                filtered = {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(raw_g).items()}
            else:
                filtered = {
                    k: (list(v) if isinstance(v, tuple) else v)
                    for k, v in asdict(cls.geometry.to_problem_geometry()).items()
                }
            filtered["consequence_class"] = cls.geometry.consequence_class
            if cls.geometry.reversibility == "irreversible":
                filtered["reversibility"] = "irreversible"
            cortex_req["geometry"] = filtered
        receipt = cortex_reason(
            cortex_req, registry=registry, journal=journal, model_config=model_config,
            caller_window=caller_window, shared_deadline=shared_deadline,
            shared_compute_limit=shared_compute_limit,
        )
        return {
            "receipt": receipt,
            "classification": cls.to_dict(),
            "epistemic_state": ("CONTRADICTED" if receipt.get("abstention_state") == "REFUTED"
                                else "SUPPORTED" if receipt.get("abstention_state") == "NONE"
                                else "UNRESOLVED_ABSTAIN"),
            "disposition": cls.disposition if receipt.get("abstention_state") == "NONE" else (
                "handoff" if receipt.get("abstention_state") == "HUMAN_REVIEW_REQUIRED" else "abstain"
            ),
            "authority_created": False,
            "execution_authority": "none",
        }

    cls = classify_geometry(
        request, formalizer=formalizer, backtranslator=backtranslator,
        consequence_class=cc, live=live, adaptive=adaptive,
    )
    if (
        adaptive
        and cls.wake_tissue
        and cls.route_key not in _NON_ADAPTIVE_ROUTES
        and cls.origin != "abstain"
        and (
            cls.abstention_state == "NONE"
            or (cls.origin == "deterministic_classifier" and cls.abstention_state == "CAPABILITY_DEFICIT")
        )
    ):
        from .adaptive_substrate import run_adaptive_substrate
        adaptive_req = request if isinstance(request, Mapping) else {"raw_text": request}
        out = run_adaptive_substrate(
            adaptive_req,
            classification=cls.to_dict(),
            registry=registry,
            journal=journal,
            model_config=model_config,
            caller_window=caller_window,
            shared_deadline=shared_deadline,
            shared_compute_limit=shared_compute_limit,
            economy_config=economy_config,
        )
        spec = GEOMETRY_ROUTES[cls.route_key]
        is_prob = bool(spec.get("probabilistic", cls.primary_family in PROBABILISTIC_FAMILIES))
        correlated = "correlated_model_family" in cls.shared_dependencies
        pre_guard_disp = out["disposition"]
        guarded_disp, guard_reasons = _guard_disposition(
            pre_guard_disp,
            geometry=cls.geometry,
            epistemic_state=out["epistemic_state"],
            is_probabilistic=is_prob,
            correlated=correlated,
        )
        if (
            out.get("abstention_state") in ("ALGEDONIC_BYPASS", "EFFERENCE_UNREADABLE_LATCH")
            and pre_guard_disp == "handoff"
        ):
            guarded_disp = "handoff"
            guard_reasons = [
                r for r in guard_reasons if r != f"epistemic_state={out['epistemic_state']}"
            ] + [f"mandatory_handoff={out['abstention_state']}"]
        out["disposition"] = guarded_disp
        if guard_reasons:
            out.setdefault("guard_reasons", []).extend(guard_reasons)
        return out
    if cls.abstention_state != "NONE":
        return {
            "receipt": None,
            "classification": cls.to_dict(),
            "status": "ABSTAIN",
            "abstention_state": cls.abstention_state,
            "epistemic_state": cls.epistemic_state,
            "disposition": cls.disposition,
            "authority_created": False,
            "execution_authority": "none",
        }

    # Exact arithmetic shortcut executes directly on cognition.exact (never wakes tissues/LLMs).
    if cls.route_key == "exact_arithmetic" and cls.extracted_expression is not None:
        usable, why = registry.usable("cognition.exact")
        if not usable:
            return {
                "receipt": None,
                "classification": cls.to_dict(),
                "status": "ABSTAIN",
                "abstention_state": "CAPABILITY_DEFICIT",
                "reason": why,
                "epistemic_state": "UNRESOLVED_ABSTAIN",
                "disposition": "abstain",
                "authority_created": False,
                "execution_authority": "none",
            }
        req = {
            "problem_id": pid,
            "operation": "calculate",
            "data": {"expression": cls.extracted_expression},
            "geometry": {"epistemic_class": "arithmetic", "consequence_class": cls.geometry.consequence_class},
        }
        receipt = cortex_reason(
            req, registry=registry, journal=journal, model_config=model_config,
            caller_window=caller_window, shared_deadline=shared_deadline,
            shared_compute_limit=shared_compute_limit,
        )
        return {
            "receipt": receipt,
            "classification": cls.to_dict(),
            "epistemic_state": "SUPPORTED" if receipt.get("abstention_state") == "NONE" else "UNRESOLVED_ABSTAIN",
            "disposition": cls.disposition if receipt.get("abstention_state") == "NONE" else "abstain",
            "authority_created": False,
            "execution_authority": "none",
        }

    # Tier-0 or dual-channel verified AST: check target family eligibility honestly.
    cap_id = f"cognition.{cls.primary_family}"
    usable, why = registry.usable(cap_id)
    return {
        "receipt": None,
        "classification": cls.to_dict(),
        "status": "CLASSIFIED" if usable else "CAPABILITY_DEFICIT",
        "capability_id": cap_id,
        "capability_usable": usable,
        "reason": None if usable else why,
        "abstention_state": "NONE" if usable else "CAPABILITY_DEFICIT",
        "epistemic_state": cls.epistemic_state if usable else "UNRESOLVED_ABSTAIN",
        "disposition": cls.disposition if usable else "abstain",
        "authority_created": False,
        "execution_authority": "none",
    }
