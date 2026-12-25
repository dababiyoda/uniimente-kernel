"""The executable IntelligenceGenome library, projected onto GREG's one cognition path.

Each module listed in ``MODULES`` exports ``INTELLIGENCES`` (a list of ``Executable``). This library:

* validates every genome and refuses duplicate ids, families or operations, and any promotion (``promotes``)
  that would not answer the promoted family's requests;
* projects each onto the existing family catalog (``greg/cognition/catalog.py``) as
  ``(layer, (operation,), (epistemic_class,), "genome_certificate", dependency)``, so the existing
  CapabilityRegistry, eligibility, isolated worker, independent verifier, receipt and competence
  settlement apply unchanged - there is no second registry, router or ledger;
* adapts ``solve`` to the worker's result shape and ``verify`` to the verifier's check table.

Modules are imported lazily by family, so a worker that runs one intelligence imports one module.
Registration in the catalog never attaches anything: non-seed families start VERIFIED (registered,
withheld) and only a founder CAPABILITY_ATTACH makes one usable on a body (``catalog.initial_state``).
"""
from __future__ import annotations

from functools import lru_cache
import importlib

from .contract import Executable, GenomeError

# module path -> layer it implements (documentation; each genome declares its own layer)
MODULES = (
    "greg.cognition.genomes.flow",          # L3 graph max-flow / min-cut; capacity expansion compiler
    "greg.cognition.genomes.node_cut",      # L3 exact minimum S-T vertex cut with a Menger certificate
    "greg.cognition.genomes.forecasting",   # L3 time-series forecasting with calibrated quantiles
    "greg.cognition.genomes.decision",      # L3 decision analysis (preposterior / value of information)
    "greg.cognition.genomes.basal",         # L1 basal / primitive intelligences
    "greg.cognition.genomes.collective",    # L2 distributed / collective intelligences
    "greg.cognition.genomes.solvers_b",     # L3 further direct mathematical intelligences (batch B)
    "greg.cognition.genomes.solvers_c",     # L3 mechanism design, verification, control, causal (batch C)
    "greg.cognition.genomes.graph_or",      # L3 assignment, matching, critical path, min-cost flow (pack A)
    "greg.cognition.genomes.stochastic",    # L3 Monte Carlo expectation, BCa bootstrap, small MILP (pack B)
    "greg.cognition.genomes.strategic",     # L3 pack C: bimatrix Nash, mechanism DSIC/IR check, fair liveness
    "greg.cognition.genomes.developmental",  # L4 developmental / target-state repair
    "greg.cognition.genomes.competitors",   # L3 promoted competitors of SUPERSEDED genomes (own genomes)
    "greg.cognition.genomes.solvers_d",     # L3 batch D: MaxSAT, bin packing, reconciliation QP, communities, L-BFGS-B
    "greg.cognition.genomes.crowd",         # L2 one-step weighted crowd vote (#179 acquisition target)
    "greg.cognition.genomes.basal_b",       # L1 batch B: token-bucket admission (rate control), NLMS online learner
    "greg.cognition.genomes.collective_b",  # L2 batch B: ecology bidding as a priced task auction (Bertsekas)
    "greg.cognition.genomes.developmental_b",  # L4 batch B: graph diffusion (harmonic label propagation)
    "greg.cognition.genomes.developmental_hybrid",  # L4 recombined: central plan audited by the local repair rules
    "greg.cognition.genomes.formal",        # L3 property-based testing (counterexample search)
    "greg.cognition.genomes.basal_memory",  # L1 associative memory (Hebbian Hopfield recall)
    "greg.cognition.genomes.developmental_ca",  # L4 cellular-automaton pattern regeneration
    "greg.cognition.genomes.evolutionary",  # L3 genetic algorithm (factored binary) and MAP-Elites quality-diversity
    "greg.cognition.genomes.centrality",    # L3 exact top-k betweenness-critical nodes (batched sparse Brandes)
    "greg.cognition.genomes.search",        # L3 search: IDA* (memory-bounded optimal), beam (flow shop), MCTS (Hex)
    "greg.cognition.genomes.strategic_b",   # L3 strategic pack B: repeated games, Nash bargaining, Stackelberg
    "greg.cognition.genomes.formal_b",      # L3 batch B: resolution proofs, MDL model selection, convex QP duality
    "greg.cognition.genomes.control_b",     # L3 robust tube MPC; L1 CUSUM signal sensing, Hamming/SECDED correction
    "greg.cognition.genomes.forecasting_b",  # L5 judgmental forecast pooling; L3 scenario fans by scenario reduction
    "greg.cognition.genomes.active_inference",  # L5 active inference: expected-free-energy sequential fault diagnosis
    "greg.cognition.genomes.search_b",      # L3 novelty search, L3 selection hyper-heuristic, L4 role differentiation
    "greg.cognition.genomes.ecology",       # L2 ecology bidding: compute budget among solver species by reputation
    "greg.cognition.genomes.workspace",     # L5 global workspace: salience-gated selective broadcast on a narrow bus
    "greg.cognition.genomes.formal_types",  # L3 type-level guarantees: Hindley-Milner principal types, certificates
    "greg.cognition.genomes.membranes",     # L4 bounded, selective membranes between compartments under damage
    "greg.cognition.genomes.ecology_dynamics",  # L2 ecology dynamics: niches, succession, invasion, extinction
    "greg.cognition.genomes.forecasting_robust",  # L3 robust level-shift-aware median forecasting distribution
    "greg.cognition.genomes.patterns_genome",  # L3 statistical, graph, institutional, and alchemy pattern motifs
    "greg.cognition.genomes.symbolic_law",  # L3 sparse symbolic regression (STLSQ/OMP + MDL + units)
    "greg.cognition.genomes.temporal_check",  # L3 explicit-state LTL/CTL temporal model checker
    "greg.cognition.genomes.info_theory",  # L3 parameter-free NCD, MDL, and directed transfer entropy
    "greg.cognition.genomes.topology_transport",  # L3 0D/1D persistent homology and Wasserstein/Sinkhorn OT
    "greg.cognition.genomes.dynamical_queueing",  # L3 SDE twin, M/M/c & Kingman G/G/c, Lyapunov stability
    "greg.cognition.genomes.spectral_kalman",  # L3 FFT coherence, Haar wavelets, Kalman & SIR particle filter
    "greg.cognition.genomes.ergodic_submodular",  # L3 ergodic Kelly, CVaR LP, lazy-greedy submodular maximization
    "greg.cognition.genomes.program_analysis",  # L3 AST taint/sink/guard analyzer & metamorphic fuzzer (L4 gate)
    "greg.cognition.genomes.social_choice_shapley",  # L3 Schulze/Kemeny-Young, Shapley attribution, DRF allocation
    "greg.cognition.genomes.experimental_stopping",  # L3 BOED, Wald SPRT, Secretary & Gittins optimal stopping
    "greg.cognition.genomes.hyperdimensional_genome",  # L1 10,000-bit HDC/VSA analogy under bit noise
    "greg.cognition.genomes.fast_weights_genome",      # L1 MesaNet Tikhonov-anchored RLS + RCDL + 2% rollback
    "greg.cognition.genomes.difflogic_genome",         # L1 DiffLogic 16-op relaxation -> zero-float uint64 circuits
    "greg.cognition.genomes.active_inference_v2",      # L5 repaired variational EFE POMDP (v1 preserved untouched)
    "greg.cognition.genomes.wasm_metabolism_genome",   # L3 fuel-metered core Wasm capsules (greg:cognition@0.1.0)
)
PROOF_CLASS = "genome_certificate"
PROOF_FIELDS = ("intelligence_id", "version", "evidence_type", "inputs_digest", "certificate", "limits")


def _import(name: str):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:          # a library module not yet built is absent, not an error
            return None
        raise


@lru_cache(maxsize=1)
def executables() -> dict[str, Executable]:
    """family -> Executable, validated, with ids, families and operations unique and every promotion checked."""
    out, ids, ops = {}, set(), set()
    for name in MODULES:
        module = _import(name)
        if module is None:
            continue
        for item in getattr(module, "INTELLIGENCES", ()):
            g = item.genome.validate()
            if g.family in out or g.intelligence_id in ids or g.operation in ops:
                raise GenomeError(f"duplicate genome identity: {g.intelligence_id}")
            out[g.family] = item
            ids.add(g.intelligence_id)
            ops.add(g.operation)
    check_promotions(out)
    return out


def check_promotions(items: dict[str, Executable]) -> None:
    """A promotion must answer the promoted family's requests: same native geometry, a standalone decision (a
    composition stage is never routed alone), no input that family did not need, every output that family
    declares (so the Competency Compiler never rejects it as answering a relaxation of that family's question),
    and a deployable competitor to promote (an oracle reference is not a mechanism); one promotion per family and
    no chains. Raises GenomeError otherwise."""
    promoted = [x.promotes for x in items.values() if x.promotes is not None]
    for family, item in items.items():
        if item.promotes is None:
            continue
        former = items.get(item.promotes)
        if (former is None or item.promotes == family or former.promotes is not None
                or promoted.count(item.promotes) > 1
                or former.genome.epistemic_class != item.genome.epistemic_class
                or not item.genome.standalone_decision
                or not set(item.genome.required_inputs) <= set(former.genome.required_inputs)
                or not set(former.genome.output_contract) <= set(item.genome.output_contract)
                or not former.competitor_deployable):
            raise GenomeError(f"{item.genome.intelligence_id}: invalid promotion of {item.promotes!r}")


def promotions() -> dict[str, str]:
    """family whose competitor was promoted -> the family that promotes it into a genome of its own."""
    return {x.promotes: family for family, x in executables().items() if x.promotes is not None}


def catalog_families() -> dict[str, tuple]:
    """The projection ``catalog.FAMILIES`` merges: family -> (layer, ops, classes, proof class, dependency)."""
    return {family: (x.genome.layer, (x.genome.operation,), (x.genome.epistemic_class,), PROOF_CLASS,
                     x.genome.dependency)
            for family, x in executables().items()}


def genome(family: str):
    return executables()[family].genome


def run(family: str, data: dict, geometry: dict) -> dict:
    """Worker adapter: an intelligence's ``solve`` -> the cognition worker's result shape."""
    from greg.cognition.contracts import digest
    item = executables()[family]
    g = item.genome
    budget = {"latency_s": float(geometry.get("latency_limit", 5.0)) * 0.8,
              "compute": int(geometry.get("compute_limit", 10000))}
    out = item.solve(data, budget)
    if not isinstance(out, dict) or set(out) != {"output", "certificate", "status", "missing"}:
        raise GenomeError(f"{family} returned an invalid solve result")
    proof = {"intelligence_id": g.intelligence_id, "version": g.version, "evidence_type": g.evidence_type,
             "inputs_digest": digest(data), "certificate": out["certificate"],
             "limits": list(g.known_failure_modes)}
    status = {"ANSWER": "ANSWER", "ABSTAIN": "ABSTAIN", "UNKNOWN": "UNKNOWN"}[out["status"]]
    return {"output": out["output"], "proof": proof, "status": status,
            "formal_validity": "VALID_CONDITIONAL_ON_MODEL" if g.evidence_type in (
                "exact_calculation", "optimality_certificate", "exhaustive_check") and status == "ANSWER"
            else "NOT_APPLICABLE",
            "missing_information": out["missing"], "empirical_validity": "WORLD_UNVERIFIED"}


def check(family: str, data: dict, output, proof: dict) -> dict:
    """Verifier adapter: the intelligence's independent check plus envelope bindings."""
    from greg.cognition.contracts import digest
    item = executables()[family]
    g = item.genome
    checks = {"genome_identity": proof.get("intelligence_id") == g.intelligence_id and proof.get("version") == g.version,
              "evidence_type_declared": proof.get("evidence_type") == g.evidence_type,
              "inputs_bound": proof.get("inputs_digest") == digest(data)}
    if output is not None:
        for name, ok in item.verify(data, output, proof.get("certificate") or {}).items():
            checks[f"independent:{name}"] = bool(ok)
    return checks
