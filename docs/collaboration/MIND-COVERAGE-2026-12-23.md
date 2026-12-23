# GREG Mind coverage, carried forward to 2026-12-23

Successor to [`MIND-COVERAGE-2026-12-18.md`](MIND-COVERAGE-2026-12-18.md), which is unchanged. Built by `scripts/build_mind_coverage_delta.py` from that record and [one recorded trace](../evidence/greg-mind-exercise/2026-12-23/README.md). Machine-readable: [`MIND-COVERAGE-2026-12-23.json`](MIND-COVERAGE-2026-12-23.json).

EXERCISED means used inside a GREG mission on the durable mission path, with a retained receipt. It says nothing about benefit. The missions were signed with a test key on a temporary body: no founder use, VEPMC 0. Every other status is carried forward; no genome is founder-attached.

| Layer | INTEGRATED | BENCHMARKED | ADMITTED | EXERCISED |
|---|---:|---:|---:|---:|
| 1: PRIMITIVE / BASAL INTELLIGENCE | 0 | 2 | 21 | 0 |
| 2: DISTRIBUTED / COLLECTIVE INTELLIGENCE | 0 | 0 | 8 | 0 |
| 3: SOLVER / MACRO-COGNITIVE INTELLIGENCE | 7 → 3 | 18 | 62 | 6 → 10 |
| 3.mental_models: Section 6 mental models as executable operators | 33 → 0 | 0 | 0 | 0 → 33 |
| 4: DEVELOPMENTAL / MORPHOGENETIC INTELLIGENCE | 1 | 2 | 17 | 1 |
| 5: META-INTELLIGENCE / INSTITUTIONAL COLLECTIVE COGNITION | 25 → 13 | 8 | 2 | 1 → 13 |

## Moved to EXERCISED (49)

| Item | Trace step | Ledger seq | Receipt field |
|---|---|---:|---|
| `L3.opt.linear` | shard-suite | 264 | `result.objective_value` |
| `L3.adv.strongest_opposing` | split-claim | 276 | `operator_analyses.steelmanning` |
| `L3.adv.assumption_attacks` | demand-model | 300 | `selected_receipt.evaluator_result.findings.1` |
| `L3.fc.reference_class` | verifier-rate | 324 | `method_or_composition_selected` |
| `MM.first_principles` | shard-suite | 264 | `operator_analyses.first_principles` |
| `MM.inversion` | shard-suite | 264 | `dissent.2` |
| `MM.reference_class` | verifier-rate | 324 | `method_or_composition_selected` |
| `MM.bayesian_updating` | verifier-rate | 324 | `operator_analyses.bayesian_updating` |
| `MM.fermi_decomposition` | paid-runners | 288 | `operator_analyses.fermi_decomposition` |
| `MM.sensitivity_analysis` | paid-runners | 288 | `sensitivity.inputs` |
| `MM.expected_value` | split-claim | 276 | `operator_analyses.expected_value` |
| `MM.value_of_information` | pilot-split | 336 | `method_or_composition_selected` |
| `MM.opportunity_cost` | split-claim | 276 | `operator_analyses.opportunity_cost` |
| `MM.optionality` | pilot-split | 336 | `operator_analyses.optionality` |
| `MM.reversibility` | release-check | 312 | `requirements.3` |
| `MM.anti_ruin` | paid-runners | 288 | `requirements.3` |
| `MM.premortem` | shard-suite | 264 | `dissent.1` |
| `MM.counterfactuals` | split-claim | 276 | `operator_analyses.counterfactuals` |
| `MM.steelmanning` | split-claim | 276 | `operator_analyses.steelmanning` |
| `MM.falsification` | shard-suite | 264 | `requirements.1` |
| `MM.constraint_analysis` | shard-suite | 264 | `operator_analyses.constraint_analysis` |
| `MM.bottleneck` | import-cut | 252 | `method_or_composition_selected` |
| `MM.systems_thinking` | duration-control | 372 | `operator_analyses.systems_thinking` |
| `MM.second_order_effects` | shard-suite | 264 | `requirements.2` |
| `MM.feedback_loops` | duration-control | 372 | `method_or_composition_selected` |
| `MM.game_theory` | gate-inspection | 348 | `method_or_composition_selected` |
| `MM.mechanism_design` | slot-allocation | 360 | `method_or_composition_selected` |
| `MM.control_point_analysis` | import-cut | 252 | `operator_analyses.control_point_analysis` |
| `MM.dependency_analysis` | import-cut | 252 | `operator_analyses.dependency_analysis` |
| `MM.backcasting` | pilot-split | 336 | `operator_analyses.backcasting` |
| `MM.weakest_link_reasoning` | verifier-rate | 324 | `operator_analyses.weakest_link_reasoning` |
| `MM.marginal_analysis` | shard-suite | 264 | `operator_analyses.marginal_analysis` |
| `MM.pareto_analysis` | shard-suite | 264 | `requirements.3` |
| `MM.power_law_reasoning` | shard-suite | 264 | `operator_analyses.power_law_reasoning` |
| `MM.portfolio_concentration` | shard-suite | 264 | `operator_analyses.portfolio_concentration` |
| `MM.asymmetry_analysis` | paid-runners | 288 | `operator_analyses.asymmetry_analysis` |
| `MM.regenerative_impact_analysis` | slot-allocation | 360 | `operator_analyses.regenerative_impact_analysis` |
| `L5.loop.observe_to_geometry` | paid-runners | 288 | `geometry` |
| `L5.loop.independent_first_pass` | two-views | 203 | `metaconsensus.questions` |
| `L5.loop.inhibit_weak_routes` | gate-inspection | 348 | `methods_rejected.0` |
| `L5.loop.dissent` | two-views | 203 | `metaconsensus.dissent` |
| `L5.loop.compare_alternatives` | gate-inspection | 348 | `methods_considered` |
| `L5.loop.residual_gap_genesis` | area-to-job | 384 | `method_or_composition_selected` |
| `L5.problem_geometry` | shard-suite | 264 | `geometry` |
| `L5.epistemic_vs_authority` | paid-runners | 288 | `authority_state` |
| `L5.high_risk_rule` | paid-runners | 288 | `requirements.1` |
| `L5.cognitive_receipts` | shard-suite | 264 | `receipt_id` |
| `L5.buildability` | area-to-job/deficit | 165 | `capability_deficit.buildability` |
| `L5.reality_ledger` | shard-suite | 264 | `reality_ledger` |

## Still INTEGRATED (17)

| Item | Why |
|---|---|
| `L3.semantic` | needs a language model; none is configured and none was called |
| `L3.adv.red_team` | the rule-based verifier ran, but nothing searched for abuse cases or exploit paths; the Foundry half is not reachable from a mission |
| `L3.human_adjudication` | the question reached the human route, but a test key signed the answer; no person judged |
| `L4.organ_formation` | Genesis formed one function, not an organ; the item stays a precursor |
| `L5.loop.observe_outcome_credit` | methods were credited from an independent re-derivation; no real-world outcome was observed |
| `L5.leverage_compiler` | `foundry.lawful_leverage` has no mission capability: only read-only CLI commands and tests call it |
| `L5.asymmetric_objective` | `foundry.lawful_leverage` has no mission capability: only read-only CLI commands and tests call it |
| `L5.goal_gravity` | missions were ordered and a deficit asked for its attach, but the goal loop itself (`greg.gravity.step`) runs only from the read-only CLI and no persistent goal was signed |
| `L5.asymmetry_production_line` | `foundry.lawful_leverage` has no mission capability: only read-only CLI commands and tests call it |
| `L5.antifragility` | routing credits a failure only after measured learning from it; nothing failed in the run |
| `L5.community` | served by a Mission Control projection; no community evidence entered a mission |
| `L5.new_intelligence` | Genesis acquired an installed algorithm; it generated no new intelligence |
| `L5.metrics_distinct` | served by a Mission Control projection, not by a mission |
| `L5.interp.meniscus` | `foundry.lawful_leverage` has no mission capability: only read-only CLI commands and tests call it |
| `L5.interp.deterrence` | a CI question has no misconduct to deter; a staged case would not be a real use |
| `L5.interp.victim_protection` | a CI question has no affected person; a staged case would not be a real use |
| `L5.interp.collateral_vector` | no request declared harm to anyone, so the vector was empty on every receipt |
