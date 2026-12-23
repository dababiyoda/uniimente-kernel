# GREG Mind coverage, carried forward to 2026-12-18

Successor to [`MIND-COVERAGE-2026-10-21.md`](MIND-COVERAGE-2026-10-21.md), which is frozen and unchanged. Built by `scripts/build_mind_coverage_delta.py` from that record, the genome library and [the evidence index](../evidence/greg-mind-evidence-index.json); checked by `tests/unit/test_mind_coverage_delta.py`. Machine-readable: [`MIND-COVERAGE-2026-12-18.json`](MIND-COVERAGE-2026-12-18.json).

This record changes no code, routing, rule or authority, and attaches nothing.

## Rules

- An item's status is the higher of its 2026-10-21 status and what the genomes built for it now hold.
- ADMITTED only when the genome's admission verdict is DEFAULT_FOR_GEOMETRY or NICHE_CAPABILITY at its current version; any other frozen verdict is BENCHMARKED (a refuted genome still counts as tried).
- ATTACHED and EXERCISED are carried forward, not re-audited. No genome is founder-attached.
- Section 31 verdicts are carried forward unchanged; condition 1's executor list is recomputed below.
- A genome marked PARTIAL covers one facet of a broader item: it is recorded beside the item and never raises its status (ecology bidding: the bidding facet only).
- INTEGRATED when the item has a consumer on GREG's path: a directive mental model whose operator runs in the Competency Compiler, or a Layer 5 item in CONSUMERS (file, symbol and test checked).

## Counts by layer, then and now

| Layer | ABSENT | INVENTORIED | IMPLEMENTED | INTEGRATED | BENCHMARKED | ADMITTED | ATTACHED | EXERCISED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1: PRIMITIVE / BASAL INTELLIGENCE | 5 → 0 | 1 → 0 |  |  | 0 → 2 | 17 → 21 |  |  |
| 2: DISTRIBUTED / COLLECTIVE INTELLIGENCE |  |  |  | 1 → 0 |  | 7 → 8 |  |  |
| 3: SOLVER / MACRO-COGNITIVE INTELLIGENCE | 21 → 0 | 1 → 0 |  | 7 | 13 → 18 | 45 → 62 |  | 6 |
| 3.mental_models: Section 6 mental models as executable operators |  |  | 19 → 0 | 14 → 33 |  |  |  |  |
| 4: DEVELOPMENTAL / MORPHOGENETIC INTELLIGENCE | 3 → 0 | 1 → 0 |  | 1 | 1 → 2 | 14 → 17 |  | 1 |
| 5: META-INTELLIGENCE / INSTITUTIONAL COLLECTIVE COGNITION |  |  | 6 → 0 | 19 → 25 | 8 | 2 |  | 1 |

## Items whose status moved (58)

| Item | Requirement | 2026-10-21 | Now | Genome (verdict, version) or consumer | Facet or change |
|---|---|---|---|---|---|
| `L1.local_sensing` | local sensing | ABSENT | **ADMITTED** | `basal_cusum_detect` (DEFAULT_FOR_GEOMETRY, 1.0.0) | change detection on a local signal |
| `L1.associative_microcircuits` | associative microcircuits | INVENTORIED | **BENCHMARKED** | `basal_hopfield` (SUPERSEDED, 1.0.0) |  |
| `L1.local_error_correction` | local error correction | ABSENT | **ADMITTED** | `basal_hamming_correct` (NICHE_CAPABILITY, 1.0.0) |  |
| `L1.rate_control` | rate control | ABSENT | **ADMITTED** | `basal_token_bucket` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `L1.eval.associative_networks` | evaluate associative networks | ABSENT | **BENCHMARKED** | `basal_hopfield` (SUPERSEDED, 1.0.0) |  |
| `L1.eval.small_local_learners` | evaluate small local learners | ABSENT | **ADMITTED** | `basal_nlms` (NICHE_CAPABILITY, 1.0.0) | normalised LMS, one small local learner |
| `L2.ecological` | Ecological intelligence (diversity, niches, succession, exti | INTEGRATED | **ADMITTED** | `collective_auction` (SUPERSEDED, 1.0.0); `collective_ecology_bidding` (DEFAULT_FOR_GEOMETRY, 1.0.0); `collective_ecology_dynamics` (DEFAULT_FOR_GEOMETRY, 1.0.0) | PARTIAL: the bidding facet; superseded; PARTIAL: the bidding/niche-allocation facet only; niches, replicator succession, invasion, extinction, migration and an immigration floor for rare strategies; simulated world |
| `L3.con.sat` | SAT | ABSENT | **ADMITTED** | `maxsat_cpsat` (DEFAULT_FOR_GEOMETRY, 1.0.0) | MaxSAT (weighted); plain SAT is its zero-soft-clause case |
| `L3.opt.convex` | convex optimization | ABSENT | **ADMITTED** | `convex_qp_dual` (DEFAULT_FOR_GEOMETRY, 1.0.0); `reconcile_qp` (NICHE_CAPABILITY, 1.0.0) | convex QP with a duality certificate; QP reconciliation |
| `L3.opt.packing` | packing | ABSENT | **ADMITTED** | `binpack_cpsat` (DEFAULT_FOR_GEOMETRY, 1.0.0) | bin packing |
| `L3.graph.centrality` | centrality | ABSENT | **ADMITTED** | `graph_betweenness_topk` (DEFAULT_FOR_GEOMETRY, 1.0.0) | exact top-k betweenness |
| `L3.graph.community_topology` | community / topology analysis | ABSENT | **ADMITTED** | `community_louvain` (DEFAULT_FOR_GEOMETRY, 1.0.0) | communities; other topology analysis not covered |
| `L3.ctl.robust` | robust control | ABSENT | **ADMITTED** | `control_robust_tube` (DEFAULT_FOR_GEOMETRY, 1.1.0) | robust tube MPC |
| `L3.search.beam` | beam search | ABSENT | **ADMITTED** | `search_beam` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `L3.search.mcts` | Monte Carlo tree search | ABSENT | **BENCHMARKED** | `search_mcts` (EXPERIMENTAL, 1.1.0) |  |
| `L3.search.iterative_deepening` | iterative deepening | ABSENT | **ADMITTED** | `search_ida_star` (DEFAULT_FOR_GEOMETRY, 1.0.0) | IDA* |
| `L3.evo.ga` | genetic algorithms | ABSENT | **BENCHMARKED** | `evo_ga_factored` (EXPERIMENTAL, 1.1.0) |  |
| `L3.evo.quality_diversity` | quality-diversity | ABSENT | **ADMITTED** | `evo_map_elites` (DEFAULT_FOR_GEOMETRY, 1.0.0) | MAP-Elites |
| `L3.evo.novelty` | novelty search | ABSENT | **ADMITTED** | `evo_novelty_search` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `L3.evo.hyperheuristics` | hyperheuristics | ABSENT | **ADMITTED** | `hyper_select_lowlevel` (NICHE_CAPABILITY, 1.0.0) |  |
| `L3.info.mdl` | compression / minimum description | ABSENT | **ADMITTED** | `mdl_model_select` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `L3.game.repeated` | repeated games | ABSENT | **ADMITTED** | `game_repeated_sustain` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `L3.game.bargaining` | bargaining models | ABSENT | **BENCHMARKED** | `game_nash_bargaining` (SUPERSEDED, 1.0.0) |  |
| `L3.game.commitment` | credible commitment analysis | ABSENT | **ADMITTED** | `game_stackelberg_commit` (DEFAULT_FOR_GEOMETRY, 1.0.0) | Stackelberg commitment |
| `L3.formal.theorem_proving` | theorem proving / proof assistants | ABSENT | **ADMITTED** | `prove_resolution` (DEFAULT_FOR_GEOMETRY, 1.0.0) | propositional resolution proofs; no proof assistant |
| `L3.formal.type_level` | type-level guarantees | INVENTORIED | **ADMITTED** | `formal_type_infer` (DEFAULT_FOR_GEOMETRY, 1.0.0) | Hindley-Milner principal types with minimal-blame refutation |
| `L3.formal.property_based` | property-based testing | ABSENT | **BENCHMARKED** | `formal_property_search` (SUPERSEDED, 1.0.0) |  |
| `L3.fc.judgmental` | judgmental forecasting | ABSENT | **BENCHMARKED** | `forecast_judgment_pool` (EXPERIMENTAL, 1.1.0) |  |
| `L3.fc.scenario` | scenario forecasts | ABSENT | **ADMITTED** | `forecast_scenarios` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `MM.first_principles` | first principles | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` first_principles | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.bayesian_updating` | Bayesian updating | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` bayesian_updating | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.fermi_decomposition` | Fermi decomposition | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` fermi_decomposition | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.expected_value` | expected value | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` expected_value | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.opportunity_cost` | opportunity cost | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` opportunity_cost | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.optionality` | optionality | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` optionality | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.counterfactuals` | counterfactuals | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` counterfactuals | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.steelmanning` | steelmanning | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` steelmanning | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.constraint_analysis` | constraint analysis | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` constraint_analysis | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.systems_thinking` | systems thinking | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` systems_thinking | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.control_point_analysis` | control-point analysis | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` control_point_analysis | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.dependency_analysis` | dependency analysis | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` dependency_analysis | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.backcasting` | backcasting | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` backcasting | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.weakest_link_reasoning` | weakest-link reasoning | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` weakest_link_reasoning | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.marginal_analysis` | marginal analysis | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` marginal_analysis | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.power_law_reasoning` | power-law reasoning | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` power_law_reasoning | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.portfolio_concentration` | portfolio/concentration reasoning | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` portfolio_concentration | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.asymmetry_analysis` | asymmetry analysis | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` asymmetry_analysis | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `MM.regenerative_impact_analysis` | regenerative-impact analysis | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` regenerative_impact_analysis | runs on the compile path; its analysis is on the receipt's operator_analyses |
| `L4.bounded_membranes` | bounded membranes | INVENTORIED | **ADMITTED** | `develop_membranes` (DEFAULT_FOR_GEOMETRY, 1.0.0) | admitted for selective one-way closure; development data do not support bounded permeability as the cause |
| `L4.differentiation` | differentiation | ABSENT | **ADMITTED** | `develop_differentiate` (DEFAULT_FOR_GEOMETRY, 1.0.0) | role differentiation |
| `L4.now.cellular_automata` | cellular automata | ABSENT | **ADMITTED** | `develop_ca_repair` (DEFAULT_FOR_GEOMETRY, 1.0.0) |  |
| `L4.now.graph_diffusion` | graph diffusion | ABSENT | **BENCHMARKED** | `develop_diffusion` (REJECTED, 1.0.0) |  |
| `L5.antifragility` | Section 21: resilience and evidence-gated antifragility | IMPLEMENTED | **INTEGRATED** | `greg/routing.py` ANTIFRAGILE_EVIDENCE | routing stops counting failures a capability measurably learned from |
| `L5.community` | Section 23: community intelligence through typed evidence | IMPLEMENTED | **INTEGRATED** | `greg/mission_control.py` def _community( | Mission Control shows typed community evidence per intake channel |
| `L5.buildability` | Section 25: BUILDABLE_NOW / EXPERIMENTAL_NOW / FRONTIER_RESE | IMPLEMENTED | **INTEGRATED** | `greg/cognition/genome_library.py` def buildability_of( | receipts and capability deficits carry buildability to Genesis |
| `L5.metrics_distinct` | Section 27: VPL and VEPMC kept distinct | IMPLEMENTED | **INTEGRATED** | `greg/mission_control.py` def vpl( | VPL is its own row, never added to VEPMC |
| `L5.reality_ledger` | Section 31.17 reality ledger | IMPLEMENTED | **INTEGRATED** | `greg/cognition/compiler.py` reality_ledger | every compile receipt carries the method's reality tier |
| `L5.interp.victim_protection` | Section 2: victim protection first-class | IMPLEMENTED | **INTEGRATED** | `greg/cognition/protection.py` def victim_exposure( | the human route receives a victim-first review order |

## Recorded but not counted (one facet of a broader item)

| Item | Stays | Genome (verdict) | Facet |
|---|---|---|---|
| `L2.ecological` | ADMITTED | `collective_auction` (SUPERSEDED) | PARTIAL: the bidding facet; superseded |
| `L2.ecological` | ADMITTED | `collective_ecology_bidding` (DEFAULT_FOR_GEOMETRY) | PARTIAL: the bidding/niche-allocation facet only |

## Section 31, condition 1: the families that had no executor

| Family (2026-10-21 wording) | Executors now | Admitted |
|---|---|---|
| associative microcircuits/networks | `basal_hopfield` SUPERSEDED | no |
| small local learners | `basal_nlms` NICHE_CAPABILITY | yes |
| rate control | `basal_token_bucket` DEFAULT_FOR_GEOMETRY | yes |
| beam/MCTS/iterative deepening | `search_beam` DEFAULT_FOR_GEOMETRY; `search_mcts` EXPERIMENTAL; `search_ida_star` DEFAULT_FOR_GEOMETRY | yes |
| GA/QD/novelty/hyperheuristics | `evo_ga_factored` EXPERIMENTAL; `evo_map_elites` DEFAULT_FOR_GEOMETRY; `evo_novelty_search` DEFAULT_FOR_GEOMETRY; `hyper_select_lowlevel` NICHE_CAPABILITY | yes |
| MDL | `mdl_model_select` DEFAULT_FOR_GEOMETRY | yes |
| repeated games/bargaining/commitment | `game_repeated_sustain` DEFAULT_FOR_GEOMETRY; `game_nash_bargaining` SUPERSEDED; `game_stackelberg_commit` DEFAULT_FOR_GEOMETRY | yes |
| theorem proving | `prove_resolution` DEFAULT_FOR_GEOMETRY | yes |
| robust control | `control_robust_tube` DEFAULT_FOR_GEOMETRY | yes |
| centrality | `graph_betweenness_topk` DEFAULT_FOR_GEOMETRY | yes |
| community/topology analysis | `community_louvain` DEFAULT_FOR_GEOMETRY | yes |
| convex optimization | `convex_qp_dual` DEFAULT_FOR_GEOMETRY; `reconcile_qp` NICHE_CAPABILITY | yes |
| judgmental and scenario forecasting | `forecast_judgment_pool` EXPERIMENTAL; `forecast_scenarios` DEFAULT_FOR_GEOMETRY | yes |
| global workspace | `meta_global_workspace` NICHE_CAPABILITY | yes |
| active inference | `meta_active_inference` SUPERSEDED | no |
| ecology bidding | `collective_ecology_bidding` DEFAULT_FOR_GEOMETRY | yes |
| differentiation | `develop_differentiate` DEFAULT_FOR_GEOMETRY | yes |
| cellular automata | `develop_ca_repair` DEFAULT_FOR_GEOMETRY | yes |
| graph diffusion | `develop_diffusion` REJECTED | no |

Still without an executor: none of the listed families. Executed but not admitted: associative microcircuits/networks, active inference, graph diffusion.

## What did not move

- **ATTACHED: empty.** No genome is founder-attached; attaching is the founder's decision.
- **EXERCISED: carried forward, not re-audited.** No new genome is claimed to have run inside a recorded mission.
- **Section 31 verdicts: unchanged** (1 PARTLY_MET, 2 PARTLY_MET, 3 PARTLY_MET, 4 MET, 5 PARTLY_MET, 6 MET, 7 PARTLY_MET, 8 PARTLY_MET, 9 MET, 10 MET, 11 MET, 12 MET, 13 MET, 14 MET, 15 PARTLY_MET, 16 MET, 17 PARTLY_MET). Condition 1 stays PARTLY_MET: its executor list is closed or narrowed as above, but most Layer 1, 2 and 4 admissions are on simulated worlds, ecological dynamics included.
- **Items still below INTEGRATED** are listed in the JSON with their 2026-10-21 notes; nothing here claims them.
- **INTEGRATED is not BENCHMARKED.** A consumer exists and is tested; no effect on a held-out or real outcome is claimed for these items.
