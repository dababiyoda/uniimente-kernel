"""The cortex's reserved families as GREG executes them today: the reconciliation record (directive section 31.17).

cortex/genome.py registers ``RESERVED_FAMILIES`` disabled: "Reserved family ...; no executor in the seed
experiment." GREG's one cognition path (greg/cognition/catalog.py, including the IntelligenceGenome library) has
since gained executors for several of those mechanisms. cortex/genome.py is frozen code of the cortex 0.2.1 seed
freeze (cortex/evaluation/freeze-v0.2.1.json; tests/unit/test_cortex_pipeline.py checks the digest), so its
registry keeps the frozen SPECIFIED status: history is not rewritten. This module is the current record beside it.

It applies cortex/genome.py's own convention - "A reserved family later implemented as a seed organ stays
registered as SUPERSEDED lineage" - to a reserved family whose declared mechanism (its failure-diversity key) now
executes on GREG's path: its current status is SUPERSEDED, with lineage naming every executor. The frozen cortex
registry carries that status only when the cortex's next version re-freezes (``frozen_record_behind``).

``EXECUTED_ON_GREG`` names executors as ``cognition.<family>`` (a catalog family) or ``module:symbol``; each note
states the coverage, because executing is not succeeding (admission verdicts live in
docs/evidence/greg-mind-evidence-index.json), and names any partial precursor that is not an executor.
``RESERVED_WITHOUT_EXECUTOR`` says why every other reserved family still has no executor anywhere; a partial
precursor does not execute the declared mechanism.
tests/unit/test_cortex_reserved_drift.py reconciles both tables with ``library.executables()`` and the catalog.

Verified here: nothing; this is data plus a read-only projection. Not verified anywhere: that an executor
implements its reserved mechanism well. Nothing here registers, enables, attaches or routes anything.
"""
from __future__ import annotations

EXECUTED_ON_GREG = {
    "cortex.graph.search": (("cognition.graph", "cognition.search", "cognition.search_astar", "cognition.grid_dijkstra",
                             "cognition.search_ida_star"),
                            "Dijkstra shortest path (networkx), weighted-grid A* and SciPy csgraph grid Dijkstra, and "
                            "memory-bounded IDA* on implicit sliding-puzzle state graphs; cognition.search_beam "
                            "(beam search over flow-shop insertion sequences), cognition.search_mcts (UCT game-tree "
                            "search for Hex moves) and cognition.formal_property_search (counterexample search over a "
                            "typed expression language) are different search mechanisms, not graph path search; nor is "
                            "cognition.evo_novelty_search (novelty-driven evolutionary search over move programs in a "
                            "maze simulator, which never reads the map as a graph)"),
    "cortex.control.feedback": (("cognition.control", "cognition.basal_pid", "cognition.control_mpc",
                                 "cognition.pid_simopt", "cognition.control_robust_tube"),
                                "clamped PID step, SIMC PI tuning, simulation-optimised PI tuning, box-constrained "
                                "linear MPC, and finite-horizon tube MPC (LQR ancillary feedback, exact error-reach "
                                "tightening) robust to a declared disturbance box on a declared linear model; no "
                                "terminal invariant set and no real plant"),
    "cortex.sequential.bandit": (("cognition.basal_bandit", "cognition.sequential"),
                                 "Thompson sampling and finite-horizon MDP backward induction"),
    "cortex.pattern.anomaly": (("cognition.pattern", "cognition.basal_cusum_detect"),
                               "population z-score anomalies (descriptive only) and two-sided CUSUM mean-shift "
                               "detection on a supplied numeric stream with a declared in-control model "
                               "(signal-level only: GREG has no physical sensors)"),
    "cortex.information.voi": (("cognition.information", "cognition.decision_preposterior",
                                "cognition.info_experiment"),
                               "scenario value of information, beta-binomial preposterior analysis and greedy "
                               "expected-information-gain test selection"),
    "cortex.game.mechanism": (("cognition.game", "cognition.game_minimax", "cognition.game_lp_dual",
                               "cognition.bimatrix_nash", "cognition.mech_vcg", "cognition.mechanism_check",
                               "cognition.game_repeated_sustain", "cognition.game_nash_bargaining",
                               "cognition.game_stackelberg_commit"),
                              "zero-sum matrix games by LP (with a duality certificate), general-sum bimatrix Nash "
                              "equilibria by support enumeration, the VCG multi-unit mechanism, exhaustive "
                              "dominant-strategy incentive-compatibility and participation checks of declared direct "
                              "mechanisms, the critical discount of a two-player repeated game under Nash-reversion "
                              "grim trigger (no optimal penal codes), the two- or three-player Nash bargaining "
                              "solution over a polytope, and the strong Stackelberg leader commitment by multiple "
                              "LPs (one follower type)"),
    "cortex.human.panel": (("cognition.human",),
                           "a typed route to authenticated human judgment: the family records the panel and "
                           "abstains HUMAN_REVIEW_REQUIRED; it never adjudicates"),
    "cortex.exact.symbolic": (("cognition.exact",), "SymPy exact calculation"),
    "cortex.search.heuristic": (("cognition.search_astar",),
                                "A* with an admissible heuristic on weighted grids; cognition.hyper_select_lowlevel "
                                "is a different mechanism (a hyper-heuristic choosing among low-level bin-packing "
                                "heuristics), not heuristic state-space search"),
    "cortex.meta.mental_models": (("greg.cognition.compiler:OPERATORS",),
                                  "typed mental-model operators in the Competency Compiler"),
    "cortex.meta.metaconsensus": (("greg.cognition.verification:metaconsensus",),
                                  "jurisdiction-preserving metaconsensus over receipts; never a majority vote"),
    "cortex.collective.hive_quorum": (("cognition.collective_quorum",),
                                      "evidence accumulation with cross-inhibition and a quorum threshold; "
                                      "cognition.collective (operation quorum) is a partial precursor only: a "
                                      "weighted-vote quorum threshold over independent observers, with no evidence "
                                      "accumulation or cross-inhibition"),
    "cortex.collective.stigmergy": (("cognition.collective_aco",),
                                    "MAX-MIN ant system with evaporating pheromone on symmetric TSP"),
    "cortex.collective.slime_network": (("cognition.collective_physarum",),
                                        "Physarum flux-conductance network design"),
    "cortex.developmental.evolutionary": (("cognition.evolutionary", "greg.cognition.evolution:cycle",
                                           "cognition.evo_ga_factored", "cognition.evo_map_elites",
                                           "cognition.evo_novelty_search"),
                                          "differential evolution over a bounded vector, P8 mutation/crossover "
                                          "of closed configuration spaces under a sealed evaluator, a generational "
                                          "GA on factored binary objectives, MAP-Elites quality-diversity "
                                          "archives and mutation-only novelty search over fixed-length move "
                                          "sequences in a maze simulator; programs in the general sense are not "
                                          "evolved"),
    "cortex.developmental.program_synthesis": (("cognition.synth_cegis",),
                                               "counterexample-guided synthesis of a fixed template's bounded "
                                               "integer parameters"),
    "cortex.developmental.constraint_release": (("cognition.develop_constraint_release",),
                                                "re-order, re-wire and recombine validated operators of one "
                                                "scheduling pipeline in a sandbox"),
    "cortex.developmental.morphogenetic": (("cognition.develop_repair",),
                                           "bounded local repair on simulated TARGET_FORM_001 lattices; beating a "
                                           "strong centralized baseline with replication (the P10 exit) is not met"),
    "cortex.developmental.mica_field": (("cognition.develop_repair",),
                                        "sink-potential waves and local adoption rules on a simulated lattice"),
    "cortex.meta.active_inference": (("cognition.meta_active_inference",),
                                     "receding-horizon expected-free-energy policy selection (risk plus epistemic "
                                     "value, horizon 2) on declared fault-diagnosis generative models, scored "
                                     "against the exact DP optimum; admission evidence decides its status"),
    "cortex.collective.ecology_market": (("cognition.collective_ecology_bidding",),
                                         "species bid optimistic success claims discounted by a proper-scoring "
                                         "reputation; a budgeted greedy auction allocates runs and restarts on a "
                                         "simulated world; admission evidence decides its status. It does not replace "
                                         "the Competency Compiler's settled competence "
                                         "(greg.cognition.compiler._settled_competence, _settled_inhibition), which "
                                         "re-ranks methods by settled outcomes without a market"),
    "cortex.probabilistic.bayes": (("cognition.probabilistic_program_exact",),
                                   "exact posterior queries over straight-line discrete generative programs (table "
                                   "and deterministic statements, observations) by variable elimination, abstaining "
                                   "above a factor-size limit; no continuous variables, recursion, MCMC or "
                                   "variational inference. Conjugate Beta-binomial updates (cognition.probabilistic, "
                                   "cognition.bayes_interval) and two-state HMM filtering (cognition.basal_bayes_filter) "
                                   "remain narrower precursors"),
    "cortex.simulation.twin": (("cognition.simulation_causal_twin",),
                               "a structural simulator of a declared causal DAG calibrated to its records (additive "
                               "quadratic equations, empirical residuals) answering do-queries by forward "
                               "simulation; the graph is declared, never learned, and a wrong graph biases every "
                               "answer. cognition.simulation (uncalibrated iid Bernoulli Monte Carlo) and "
                               "cognition.mc_expectation are not twins; cognition.causal_backdoor estimates one "
                               "average effect by adjustment without simulating the system"),
    "cortex.collective.swarm_pso": (("cognition.swarm",),
                                    "Clerc-Kennedy constricted global-best particle swarm on a declared menu objective "
                                    "under a hard evaluation budget (greg/cognition/repertoire.py swarm_minimize, "
                                    "operation admission 2026-10-16-v3 DEFAULT_FOR_GEOMETRY against differential "
                                    "evolution); the earlier no-executor record missed it because the family is named "
                                    "swarm. cognition.collective_flock (local collision-avoidance rules) and "
                                    "cognition.evolutionary (differential evolution) are different mechanisms"),
    "cortex.collective.immune": (("cognition.collective_immune_tolerance",),
                                 "online per-capability CUSUM quarantine and canary release over verification-failure "
                                 "streams, with tolerance (re-baseline and a higher threshold after a verified benign "
                                 "change) and memory (a lower threshold after a verified incident) learned only from "
                                 "records available at the step; it recommends only: acting on a recommendation stays "
                                 "with greg.genesis.Genesis.repair, which quarantines a formed capability that fails in "
                                 "service and re-forms its function through Capability Genesis (not yet fed by these "
                                 "detections). cognition.collective_immune (negative selection under a fixed "
                                 "false-alarm tolerance) remains a partial precursor"),
    "cortex.developmental.molecular_micro": (("cognition.micro_hebbian_decay",),
                                             "an associative microcircuit: decaying Hebbian synapses from binary cues "
                                             "to two outcome units with a naive-Bayes log-odds readout, forgetting "
                                             "rate by prequential loss; cognition.micro (a ternary set-point rule "
                                             "with no association or decay) is a different mechanism and "
                                             "cognition.basal_hopfield (Hebbian Hopfield recall) associates without "
                                             "decay, a partial precursor"),
    "cortex.meta.global_workspace": (("cognition.meta_workspace_arbitration",),
                                     "salience competition among GREG's admitted forecasting genomes (damped trend, "
                                     "seasonal, short cycle) on a mixed suite of forecast requests: held-back loss "
                                     "as salience, the most salient verified answer broadcast. Arbitration among "
                                     "intelligences that do not share a request contract is not covered; "
                                     "cognition.meta_global_workspace (salience-gated broadcast among one problem's "
                                     "block specialists) is a partial precursor"),
}

RESERVED_WITHOUT_EXECUTOR: dict[str, str] = {}


def reconciled() -> dict[str, dict]:
    """reserved family -> its frozen cortex record and its current status under the cortex's own convention."""
    from cortex.genome import RESERVED_FAMILIES, SEED_ORGANS, seed_registry
    registry = seed_registry()
    out = {}
    for name in RESERVED_FAMILIES:
        frozen = registry.get(f"{name}@0.1.0").profile
        if name in SEED_ORGANS:
            status, lineage, executors = frozen.lifecycle, list(frozen.lineage), [
                f"{name}@{SEED_ORGANS[name].get('version', '0.1.0')}"]
            reason = None
        elif name in EXECUTED_ON_GREG:
            executors, coverage = EXECUTED_ON_GREG[name]
            status, executors, reason = "SUPERSEDED", list(executors), None
            lineage = list(frozen.lineage) + [
                f"superseded on GREG's cognition path by {', '.join(executors)}: {coverage}"]
        else:
            status, lineage, executors = "SPECIFIED", list(frozen.lineage), []
            reason = RESERVED_WITHOUT_EXECUTOR.get(name)
        out[name] = {"status": status, "lineage": lineage, "executors": executors, "no_executor_reason": reason,
                     "frozen_lifecycle": frozen.lifecycle, "frozen_record_behind": frozen.lifecycle != status,
                     "enabled_in_cortex": frozen.enabled}
    return out
