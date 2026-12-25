"""The kind of world each frozen held-out benchmark measured competence on (directive 2026-10-07, section 31.17).

A positive held-out verdict says how a mechanism did on its benchmark; what that verdict supports depends on where
the benchmark's instances and truth came from. scripts/mind_status.py labels from this declaration, never from a
genome's own evidence-type token (a heuristic trace can come from a simulated outage process and a simulation
token does not decide whether the instance was the whole problem):

  natural_data           recorded real data, with real outcomes or the exact optimum of a declared problem on
                         real inputs (M4 series, bank call arrivals, SNDlib topologies)
  mathematical_instance  the generated instance is the whole problem and the truth is computed from it by an
                         independent exact or reference method (optimisation, games, verification, integrals of
                         declared distributions, decisions under a declared prior)
  simulated_world        a seeded generative model standing in for a process: the truth is the generator's hidden
                         state, parameter or outcome (plants, signals, reward, outage or bidder-value processes,
                         structural causal models, sampled populations), or a P6 family constructed to need
                         composition. Competence there says nothing yet about the real process it imitates.

``GENOMES`` covers every executable genome (tests/unit/test_mind_status.py fails on a genome without one and checks
the declarations against the instance generators); ``P6_FAMILIES`` covers every family a frozen P6 run measured;
``ORGANS`` is empty because no cortex organ has a frozen per-organ verdict. An undeclared benchmark is never treated
as natural or mathematical. Nothing here registers, routes or authorises anything.

The reality-ledger label rules live here too (``admission_label``, ``recipe_label``), so the ledger
scripts/mind_status.py prints and the tier a Competency Compiler receipt carries (``reality``) are one rule: a
receipt never states a stronger reality than the ledger does for the method it ran.
"""
from __future__ import annotations

WORLDS = ("natural_data", "mathematical_instance", "simulated_world")
NATURAL, MATHEMATICAL, SIMULATED = WORLDS

GENOMES = {
    # natural data
    "forecast_quantile": (NATURAL, "M4 Weekly series sampled from a finite pool of recorded data, scored on their "
                                   "real continuations"),
    # simulated worlds: truth is a hidden state, parameter or outcome of a seeded generator
    "basal_bandit": (SIMULATED, "seeded Bernoulli reward processes; truth is the generator's hidden arm means"),
    "mdl_model_select": (SIMULATED, "seeded noisy polynomial data; truth is the generator's hidden degree and a "
                                    "held-back split it never shows"),
    "forecast_judgment_pool": (SIMULATED, "seeded forecaster panels over Gaussian information blocks; truth is the "
                                          "generator's event outcomes and true probabilities"),
    "forecast_scenarios": (SIMULATED, "seeded regime-switching AR and jump processes; truth is the generator's "
                                      "conditional futures"),
    "forecast_recalibration": (SIMULATED, "seeded distorted judgments; truth is the generator's true "
                                          "probabilities"),
    "basal_bayes_filter": (SIMULATED, "seeded two-level regime signals; truth is the hidden regime tape"),
    "basal_nlms": (SIMULATED, "seeded linear streams (stationary, drifting, switching, heavy-tailed noise, correlated "
                              "features); truth is the generator's realised targets"),
    "basal_token_bucket": (SIMULATED, "seeded arrival processes (Poisson, bursty, diurnal) with sampled request "
                                      "values; truth is the offline optimum of the generated stream"),
    "develop_diffusion": (SIMULATED, "planted-partition graphs with seeded labels; truth is the generator's hidden "
                                     "classes"),
    "basal_hopfield": (SIMULATED, "seeded random or biased binary patterns and a cue corrupted by random flips; truth "
                                  "is the hidden source pattern"),
    "develop_ca_repair": (SIMULATED, "seeded elementary-CA space-time patterns with erased holes; truth is the hidden "
                                     "original pattern"),
    "basal_breaker": (SIMULATED, "seeded up/outage dependency processes; truth is the hidden outage tape"),
    "basal_cusum_detect": (SIMULATED, "seeded Gaussian or Student-t streams with a planted mean shift; truth is the "
                                      "hidden change point"),
    "basal_hamming_correct": (SIMULATED, "seeded random data blocks through a simulated bit-flip channel; truth is the "
                                         "hidden original data"),
    "control_robust_tube": (SIMULATED, "seeded linear plant models with a declared disturbance box; truth is the exact "
                                       "worst case over every disturbance vertex sequence of the model"),
    "basal_hysteresis": (SIMULATED, "seeded two-level regime signals; truth is the hidden regime tape"),
    "basal_kalman": (SIMULATED, "seeded DWNA target tracks; truth is the hidden true track"),
    "basal_pid": (SIMULATED, "seeded FOPDT plant simulations"),
    "bayes_interval": (SIMULATED, "binomial samples from a hidden true proportion"),
    "bootstrap_ci": (SIMULATED, "samples from lognormal, exponential and Pareto populations; truth is the "
                                "population parameter"),
    "causal_backdoor": (SIMULATED, "data from generating structural causal models; truth is the model's effect"),
    "collective_flock": (SIMULATED, "simulated agents on a ring"),
    "collective_immune": (SIMULATED, "multivariate-normal self samples with planted anomalies"),
    "collective_market": (SIMULATED, "synthetic lognormal private values"),
    "collective_quorum": (SIMULATED, "seeded observer panels with shared noise; truth is the hidden state"),
    "control_mpc": (SIMULATED, "simulated double-integrator plant"),
    "collective_ecology_bidding": (SIMULATED, "seeded Bernoulli solver-run processes over a hidden species x context "
                                              "competence table, with seeded outcome tapes; truth is that hidden table "
                                              "and the exact static oracle value under it"),
    "develop_membranes": (SIMULATED, "seeded resource-sharing compartment graphs with hidden supply-failure and "
                                     "Allee-threshold contamination realisations drawn from the declared damage "
                                     "model; truth is those hidden realisations"),
    "collective_ecology_dynamics": (SIMULATED, "seeded Bernoulli strategy-run streams over hidden niche competence "
                                               "tables (succession, invasion, collapse, dead strategies), with seeded "
                                               "niche sequences and outcome tapes; truth is those hidden tables and the "
                                               "clairvoyant per-round optimum under them"),
    "forecast_robust_median": (SIMULATED, "seeded positive series with log-space Student-t noise, spikes, level shifts "
                                          "and trends; truth is the generator's realised continuation"),
    "crowd_weighted_vote": (SIMULATED, "simulated crowds of seeded worker types; truth is the hidden item labels"),
    "develop_repair": (SIMULATED, "simulated TARGET_FORM_001 lattices with seeded damage and controller failures"),
    "develop_repair_hybrid": (SIMULATED, "develop_repair's simulated TARGET_FORM_001 lattices (same generator) with "
                                         "seeded damage and controller failures"),
    "mech_vcg": (SIMULATED, "synthetic bidder values and simulated bidding behaviour"),
    "pid_simopt": (SIMULATED, "seeded FOPDT plant simulations"),
    "pattern_intel": (SIMULATED, "seeded observation streams with a planted anomaly spike, paired with a dependency "
                                 "graph and typed moral-hazard predicate"),
    "symbolic_law": (SIMULATED, "seeded noisy telemetry generated from planted closed-form symbolic laws; truth is "
                                "the generator's hidden terms and coefficients"),
    "dynamical_queueing": (SIMULATED, "seeded queueing, jump-diffusion SDE, and dynamical stability models; truth is "
                                      "the model's declared rho, cliff warning, and stability state"),
    "spectral_kalman": (SIMULATED, "seeded sinusoidal phase-lag signals (plus Haar, Kalman, and SIR particle-filter "
                                   "modes); truth is the generator's planted frequency and phase lag"),
    "experimental_stopping": (SIMULATED, "seeded prior/likelihood experimental-design instances (plus Wald SPRT, "
                                         "Secretary, and Gittins modes); truth is the best experiment under the "
                                         "declared generative model"),
    # mathematical instances: the instance is the problem; truth is computed from it independently
    "assignment_lsa": (MATHEMATICAL, "generated cost matrices; exact optimum"),
    "bimatrix_nash": (MATHEMATICAL, "generated bimatrix games; equilibria checked exactly"),
    "binpack_cpsat": (MATHEMATICAL, "planted bin-packing instances; optimum known by construction"),
    "blackbox_multistart_lbfgsb": (MATHEMATICAL, "declared shifted test objectives; known minimum"),
    "collective_aco": (MATHEMATICAL, "generated TSP instances; Held-Karp or reference tours"),
    "collective_auction": (MATHEMATICAL, "generated task-agent value matrices; exact optimum by the transportation "
                                         "LP"),
    "community_louvain": (MATHEMATICAL, "planted stochastic block models; quality is the recomputed modularity"),
    "collective_physarum": (MATHEMATICAL, "generated Steiner network instances; reference heuristics"),
    "critical_path": (MATHEMATICAL, "generated project networks; exact longest path"),
    "decision_preposterior": (MATHEMATICAL, "structural recomputation on generated posteriors"),
    "develop_constraint_release": (MATHEMATICAL, "generated tardiness instances; exact DP optimum"),
    "dp_knapsack": (MATHEMATICAL, "generated knapsack instances; exact optimum"),
    "flow_capacity_plan": (MATHEMATICAL, "structural translation checks on generated networks"),
    "flow_expansion_mcf": (MATHEMATICAL, "generated relay networks; exact optimum"),
    "flow_maxflow": (MATHEMATICAL, "generated digraphs; exact max flow"),
    "flow_reinforce_greedy": (MATHEMATICAL, "generated relay networks; exact optimum"),
    "formal_property_search": (MATHEMATICAL, "generated integer functions with a planted bug or a bug-free decoy; truth "
                                             "by construction (a re-executed witness, or no bug)"),
    "game_lp_dual": (MATHEMATICAL, "generated zero-sum games; LP value"),
    "game_minimax": (MATHEMATICAL, "generated zero-sum games; LP value"),
    "graph_matching": (MATHEMATICAL, "generated graphs; exact maximum matching"),
    "graph_node_cut_exact": (MATHEMATICAL, "generated dependency-like digraphs; exact minimum vertex cut "
                                           "(Menger augmenting paths)"),
    "grid_dijkstra": (MATHEMATICAL, "generated weighted grids; exact shortest path"),
    "info_experiment": (MATHEMATICAL, "a declared prior and likelihood tables; scenarios drawn from that prior"),
    "knapsack_bnb": (MATHEMATICAL, "generated knapsack instances; exact optimum"),
    "mc_expectation": (MATHEMATICAL, "expectations of declared distributions; analytic truth"),
    "maxsat_cpsat": (MATHEMATICAL, "generated weighted MaxSAT instances; exact optimum by an independent MILP"),
    "mc_importance": (MATHEMATICAL, "Gamma upper tails; truth from the closed-form survival function"),
    "mechanism_check": (MATHEMATICAL, "declared direct mechanisms; exhaustive check"),
    "meta_active_inference": (MATHEMATICAL, "generated fault-diagnosis models (declared prior, test likelihoods, "
                                            "losses); truth is the exact Bayes-optimal expected loss by DP"),
    "milp_optimize": (MATHEMATICAL, "generated integer programmes; exact optimum"),
    "min_cost_flow": (MATHEMATICAL, "generated flow networks; exact optimum"),
    "newsvendor_compile": (MATHEMATICAL, "structural translation checks on generated scenario sets"),
    "queue_erlang": (MATHEMATICAL, "declared M/M/c parameters; exact Erlang C"),
    "reconcile_qp": (MATHEMATICAL, "generated noisy balances; exact QP optimum by exhaustive face enumeration"),
    "search_astar": (MATHEMATICAL, "generated weighted grids; exact shortest path"),
    "search_beam": (MATHEMATICAL, "generated flow-shop instances; quality is the makespan against Taillard's lower "
                                  "bound"),
    "search_ida_star": (MATHEMATICAL, "generated sliding-tile positions; exact shortest plan by exhaustive search"),
    "search_mcts": (MATHEMATICAL, "Hex positions from seeded random play with exactly one winning move (1.1.0); "
                                  "exact winning moves by exhaustive solve"),
    "synth_cegis": (MATHEMATICAL, "planted bounded synthesis tasks; exhaustive check"),
    "verify_liveness": (MATHEMATICAL, "declared transition systems; exhaustive check"),
    "verify_modelcheck": (MATHEMATICAL, "declared transition systems; exhaustive check"),
    "evo_ga_factored": (MATHEMATICAL, "generated factored landscapes (NK, deceptive traps); exact optimum for traps "
                                      "(by construction) and adjacent NK (dynamic programming), the sum of table "
                                      "maxima for random NK"),
    "evo_map_elites": (MATHEMATICAL, "declared planar arms; QD-score over the exactly computed reachable cells"),
    "graph_betweenness_topk": (MATHEMATICAL, "generated graphs; exact betweenness by an independent reference "
                                             "Brandes"),
    "prove_resolution": (MATHEMATICAL, "generated propositional and ground clause sets (pigeonhole, chains, random "
                                       "CNF); entailment decided independently by Z3"),
    "convex_qp_dual": (MATHEMATICAL, "generated dense convex QPs under linear inequalities; optimum by a long SLSQP "
                                     "run polished by an exact active-set KKT iteration"),
    "game_repeated_sustain": (MATHEMATICAL, "generated stage games (prisoner's dilemmas, discrete Cournot, random); "
                                            "exact critical discount from an independent Z3 equilibrium enumeration"),
    "game_nash_bargaining": (MATHEMATICAL, "generated payoff polytopes (random hulls, sampled concave frontiers); "
                                           "exact solution by enumerating every vertex simplex"),
    "game_stackelberg_commit": (MATHEMATICAL, "generated security, inspection and random games; leader optimum by "
                                              "independent HiGHS linear programs"),
    "evo_novelty_search": (MATHEMATICAL, "generated grid mazes of declared kinds (deceptive by design or not); exact "
                                         "maze distance field by BFS"),
    "hyper_select_lowlevel": (MATHEMATICAL, "planted zero-slack bin-packing instances; optimum known by construction "
                                            "(equal to the volume bound)"),
    "develop_differentiate": (MATHEMATICAL, "generated graphs (geometric, small-world, holed grids, random); exact "
                                            "pattern check, CP-SAT reference leader optimum and exact component "
                                            "radii"),
    "formal_type_infer": (MATHEMATICAL, "generated lambda-calculus programs with let-polymorphism over declared "
                                        "constants; truth is the principal type or ill typing decided by an "
                                        "independent algorithm W"),
    "meta_global_workspace": (MATHEMATICAL, "generated block-partitioned spin glasses with a declared bus budget; "
                                            "exact minimum energy by enumerating all 2^n assignments"),
    "temporal_check": (MATHEMATICAL, "declared finite transition systems and LTL/CTL formulas; truth is the "
                                     "exhaustive model-checking verdict and shortest lasso counterexample"),
    "info_theory": (MATHEMATICAL, "generated discrete sequence pairs and compression instances; truth is computed "
                                  "from the declared sequences via empirical information-theoretic measures"),
    "topology_transport": (MATHEMATICAL, "generated point clouds and discrete distributions; truth is exact GF(2) "
                                         "Betti_0/Betti_1 homology and Wasserstein/Sinkhorn shift detection"),
    "ergodic_submodular": (MATHEMATICAL, "declared gamble, return, and coverage instances; truth is ruin rejection, "
                                         "Kelly/CVaR LP optimum, and lazy-greedy submodular coverage"),
    "program_analysis": (MATHEMATICAL, "generated Python source snippets with planted sinks, taint flows, guards, "
                                       "or safe code; truth is static AST safety checked by an independent scanner"),
    "social_choice_shapley": (MATHEMATICAL, "declared preference ballots, cooperative games, and resource demands; "
                                            "truth is exact Schulze/Kemeny-Young, Shapley, and DRF solutions"),
    "hyperdimensional": (MATHEMATICAL, "generated bipolar/ternary hypervectors and analogy triples under bit noise; "
                                       "truth is exact regenerated target vector and full argmax cosine match"),
    "fast_weights": (MATHEMATICAL, "generated Tikhonov-anchored ridge/RLS regression streams with W_0 prior; truth is "
                                   "exact normal-equation solution via numpy.linalg.solve"),
    "difflogic": (MATHEMATICAL, "declared Boolean truth tables (<= 6 variables); truth is zero-float exhaustive "
                                "evaluation over all 2^n inputs against the compiled uint64 circuit"),
    "meta_active_inference_v2": (MATHEMATICAL, "generated fault-diagnosis models (declared prior, test likelihoods, "
                                               "losses); truth is exact variational EFE KL decomposition identity and "
                                               "Bayes-optimal expected loss"),
    "wasm_metabolism": (MATHEMATICAL, "deterministic core WebAssembly capsules under exact instruction fuel metering; "
                                      "truth is re-execution in a fresh Wasmtime Store with fuel and digest checks"),
}

# P6 composition-lift families, as each frozen run's own ``limits`` describes them.
P6_FAMILIES = {
    "F1": (SIMULATED, "constructed to need composition; truth assumes calibrated lognormal intervals"),
    "F2": (SIMULATED, "constructed to need composition; truth is the generator's hidden effects"),
    "F2R": (SIMULATED, "constructed to need two intelligences; truth is the generator's hidden effects"),
    "F2b": (SIMULATED, "PR #155 lineage: F2's generator on seeds 25-72, a subset of F2R's 25-88 (a same-instance "
                       "re-run, not fresh seeds); truth is the generator's hidden effects"),
    "F3": (MATHEMATICAL, "constructed to need two intelligences; truth is the exact optimum"),
    "F4": (SIMULATED, "constructed to need two intelligences; truth is the Bayes-optimal action under the declared "
                      "Beta(1,1) prior, not the hidden parameter: in realised value the composition is worse (-55.4 "
                      "against the uninformed constituent's -20.3), and the constituent was denied the observed "
                      "evidence"),
    "F5": (NATURAL, "real M4 data and real outcomes; the newsvendor decision layer is declared"),
    "F6": (NATURAL, "real bank call arrivals and real outcomes; the staffing decision layer is declared"),
    "F7": (NATURAL, "real SNDlib topologies, lengths, demands and loads; truth is the exact optimum of the declared "
                    "planning problem"),
    "F8": (NATURAL, "real NYC 2015 pickups and real outcomes (TLC records via FOIL); the staffing decision layer and the "
                    "Erlang C requirement are declared"),
    "F9": (NATURAL, "real durations of GREG's own Canonical CI jobs; the runner counts and the no-overhead packing model "
                    "are declared"),
}

ORGANS: dict[str, tuple[str, str]] = {}

_TABLES = {"genome": GENOMES, "p6_family": P6_FAMILIES, "organ": ORGANS}


def world(kind: str, key: str) -> str | None:
    """The declared benchmark world of a genome family, P6 family or cortex organ id; None when undeclared."""
    entry = _TABLES[kind].get(key)
    return entry[0] if entry else None


# ------------------------------------------------------------------ reality-ledger labels (section 31.17)
POSITIVE = ("DEFAULT_FOR_GEOMETRY", "NICHE_CAPABILITY")
REFUTED = ("SUPERSEDED", "REJECTED")
SUPPORTING_WORLDS = (NATURAL, MATHEMATICAL)
ALPHA = 0.05


def p_at_least(k: int, n: int) -> float:
    """One-sided exact sign test: P(X >= k) for X ~ Binomial(n, 1/2), in exact integers (no float overflow)."""
    import math
    if n == 0 or k <= 0:
        return 1.0
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def positive_label(world: str | None, why: str | None) -> tuple[str, str]:
    if world in SUPPORTING_WORLDS:
        where = "natural data" if world == NATURAL else "mathematical instances"
        return "HELDOUT_SUPPORTED", f"on {where}" + (f" ({why})" if why else "")
    if world == SIMULATED:
        return "SIMULATED", f"on a simulated world ({why})"
    return "SIMULATED", ("on a benchmark world greg/cognition/worlds.py does not declare: never claimed beyond "
                         "simulation")


def admission_label(status, measured, current, stale: bool, world, why) -> tuple[str, str]:
    """The label of a genome or organ from its frozen admission status, as the compiler routes it."""
    at = f"at version {measured}" if measured else "(no version recorded)"
    if status == "FRONTIER_HORIZON":
        return "FRONTIER", "admission placed it on the frontier horizon"
    if status in POSITIVE and not stale:
        label, where = positive_label(world, why)
        return label, f"{status} on held-out seeds {at}, measured {where}"
    if status == "EXPERIMENTAL":
        return "UNRESOLVED", "no demonstrated edge over the simple baseline on held-out seeds"
    if stale:
        return "BUILT", f"{status} was measured at version {measured}; version {current} needs re-admission"
    if status in REFUTED:
        return "BUILT", f"{status} on held-out seeds: refuted as the method for its geometry"
    if status == "COMPOSITION_ONLY":
        return "BUILT", "a composition stage: its contribution is measured through recipes"
    return "BUILT", "no frozen held-out admission (UNEVALUATED)"


def recipe_label(name: str, record: dict | None) -> tuple[str, str]:
    """The label of an executable P6 recipe from its frozen verdict (an external outcome is read by the ledger)."""
    if record is None:
        return "BUILT", "no frozen P6 verdict"
    family = record.get("family")
    world, why = P6_FAMILIES.get(family, (None, None))
    if record.get("status") == "VPL_LIFT":
        from greg.cognition.compiler import recipe_stale
        label, where = positive_label(world, why)
        stale = recipe_stale(name, record)
        if stale:
            label = "BUILT"
        return label, (f"VPL lift on held-out family {family}: {record.get('wins')} wins, {record.get('losses')} "
                       f"losses against the best constituent, measured {where}" + (f"; stale: {stale}" if stale else ""))
    wins, losses = int(record.get("wins") or 0), int(record.get("losses") or 0)
    worse, better = p_at_least(losses, wins + losses), p_at_least(wins, wins + losses)
    prefer = f"the compiler prefers {record.get('prefer')}"
    if worse < ALPHA:
        return "BUILT", (f"no lift on {family}: significantly worse than its best constituent "
                         f"(one-sided p {worse:.4g}); {prefer}")
    if better < ALPHA:
        return "UNRESOLVED", (f"no VPL lift on {family} under the frozen rule although significantly better on wins "
                              f"({wins} wins, {losses} losses, one-sided p {better:.4g}): the frozen verdict decides "
                              f"(see verdict); {prefer}")
    return "UNRESOLVED", (f"no lift on {family}: {wins} wins, {losses} losses, neither direction significant "
                          f"(one-sided p {better:.4g} better, {worse:.4g} worse); {prefer}")


def reality(method: str | None, evidence: dict) -> dict | None:
    """The reality-ledger label of the method a compile ran, by the ledger's own rule, with the benchmark world it was
    measured on. ``EXTERNALLY_VERIFIED`` is never claimed here: only scripts/mind_status.py resolves an external
    outcome, so a receipt can understate the ledger, never overstate it. None when no method ran."""
    if not method or method.startswith("human:"):
        return None
    if method.startswith("composition:"):
        from greg.cognition.composition import RECIPES
        name = method.removeprefix("composition:")
        record = (evidence.get("recipes") or {}).get(name)
        if name not in RECIPES:
            label, basis = "UNRESOLVED", "a frozen verdict for a recipe no longer in greg.cognition.composition"
        else:
            label, basis = recipe_label(name, record)
        out = {"kind": "recipe", "world": P6_FAMILIES.get((record or {}).get("family"), (None,))[0]}
    elif method.startswith("cognition."):
        from greg.cognition.catalog import CORTEX_ENTRIES
        from greg.cognition.genomes import library
        family = method.removeprefix("cognition.")
        genomes = library.executables()
        if family in genomes:
            record = (evidence.get("genomes") or {}).get(family) or {}
            status, measured, current = record.get("status"), record.get("version"), genomes[family].genome.version
            stale = bool(status in POSITIVE and measured and measured != current)
            w, why = GENOMES.get(family, (None, None))
            label, basis = admission_label(status, measured, current, stale, w, why)
            if measured and measured != current and not stale and status not in POSITIVE:
                # scripts/mind_status.py's rule: a negative or inconclusive verdict outlives a version bump
                basis += (f"; measured at version {measured}, current {current}: negative or inconclusive evidence "
                          f"persists until a re-admission replaces it")
            out = {"kind": "genome", "world": w}
        elif method in CORTEX_ENTRIES:
            record = (evidence.get("organs") or {}).get(method)
            w, why = ORGANS.get(method, (None, None))
            if record is None:
                label, basis = "BUILT", "executable cortex organ on the cognition path; no per-organ verdict"
            else:
                status, measured = record.get("status"), record.get("version")
                current = CORTEX_ENTRIES[method][0]
                stale = bool(status in POSITIVE and measured and measured != current)
                label, basis = admission_label(status, measured, current, stale, w, why)
            out = {"kind": "cortex_organ", "world": w}
        else:
            from greg.cognition import cortex
            from greg.cognition.catalog import FAMILIES
            from greg.cognition.solvers import SOLVERS
            executable = family in SOLVERS or (family == "semantic" and hasattr(cortex, "_semantic"))
            label, basis = (("BUILT", "a catalogued operation family on the cognition path; operation verdicts "
                                      "route it, none supports it beyond its own verification")
                            if family in FAMILIES and executable else
                            ("UNRESOLVED", "not an executable catalogued family"))
            out = {"kind": "catalog_family", "world": None}
    else:
        label, basis = "BUILT", "formed or constructed on this body: verified by its own certificate, no held-out verdict"
        out = {"kind": "formed", "world": None}
    return {"method": method, **out, "label": label, "basis": basis,
            "beyond_simulation": label == "HELDOUT_SUPPORTED",
            "rule": "the reality ledger's own label (scripts/mind_status.py); an external outcome is resolved only "
                    "there, so this never claims EXTERNALLY_VERIFIED"}
