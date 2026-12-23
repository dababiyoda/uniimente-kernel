# Genome admission v14: pre-registration (2026-12-23)

**Status:** pre-registered. This file is committed and pushed before `freeze.json`, and both are pushed before any held-out instance runs.

**What v14 admits.** Six new families: five cortex families that `greg/cognition/reserved.py` listed with no executor, and the short-cycle forecaster whose absence makes #391's routing refuse strongly seasonal histories with a cycle under 18.
- **Founder request:** "Build the remaining coverage gaps, all of them" (2026-12-15). "Rebuild and re-test" was chosen on 2026-12-23.
- **Built by:** session `session_0174qtqgRsbJVdBkBitTyxkf`, stacked on #391.
- **Seed claim:** #96, issuecomment-7995620129.

**The sixth reserved family needed no build.** `cortex.collective.swarm_pso` already had an executor, `cognition.swarm` (operation admission `2026-10-16-v3`). `reserved.py` now names it.

## This is the second attempt, and the first one's outcome is known

An earlier run, `2026-12-16-v12`, used seeds 2300-2329 and reported all six families DEFAULT_FOR_GEOMETRY. Its commits were never pushed and were lost with their container. Nobody can recompute it, so **it is not evidence**. It does matter here, because the author has seen it:
- **Unchanged since that run:** every solver, instance generator, score, threshold, baseline and competitor. The source was replayed from the session transcript, and the development results below equal the ones recorded before the lost run.
- **Changed since that run:** two verifiers, both stricter or corrected. An answer its own verifier refutes is scored wrong, so these changes can move a verdict.
  - `collective_immune_tolerance` 1.0.1: the verifier refuted one correct answer (seed 2322) because it restarted its CUSUM one step late after a benign record. That is fixed. It also accepted an omitted quarantine and a false recorded failure rate; it now replays the whole policy independently.
  - `simulation_causal_twin` 1.0.1: the verifier never checked the reported mean. It now checks it against its own simulation, within six standard errors.
- **What a repeat of the earlier verdicts would show:** the same code does as well on data it has not drawn. It is not independent replication by another author.

## What is fixed before the run

| Item | Value |
|---|---|
| Run id | `2026-12-23-v14` |
| Held-out seeds | 3030-3059 (`--heldout-start 3030`) |
| Rule | `RULE` verbatim; `decide()`, `COST_RATIO` 1.25 and `ALPHA` 0.05 unchanged |
| Smoke | one canonical-path smoke per family. A failure blocks DEFAULT |
| Run | once, in a clean detached worktree at the freeze commit, pinned to one core. A crash is recorded and never retried |
| Machine | starts only when the 1-minute load is below 1.5 |

**Why 3030-3059 are fresh:** no freeze on this branch uses them, and neither do the lost v12 run (2300-2329), v13 (2500-2689) or the other ranges claimed on #96 (2700-2859). They are not P8-reserved. For the two families that sample finite pools of real data, no seed draws an identity that any of those ranges or a development seed drew. 3000-3029 was rejected because 18 of its short-cycle identities had been drawn. `tests/unit/test_greg_reserved_families.py` checks this.

## The families

| Family (layer) | Candidate | Native benchmark (truth) | Baseline | Competitor |
|---|---|---|---|---|
| `probabilistic_program_exact` 1.0.0 (L3) | exact variable elimination over a discrete generative program | random programs of 22-28 statements, 4-6 late observations, an early query (independent exact elimination; correct within TV 0.01) | prior by ancestral sampling | likelihood weighting, 20,000 samples |
| `simulation_causal_twin` 1.0.1 (L3) | simulator calibrated on a declared causal graph, run under do() | random 7-node quadratic systems, 600 records (true equations, 400,000 rows; correct within 0.1 sd) | mean of the 50 nearest records | quadratic backdoor g-formula |
| `collective_immune_tolerance` 1.0.1 (L2) | CUSUM quarantine and release; tolerance and memory learned from verified records | 8 capabilities x 400 steps, 3-5 incidents, 1-3 benign changes (the schedule) | quarantine above a 15% failure rate | the same CUSUM without learning |
| `micro_hebbian_decay` 1.0.0 (L4) | decaying Hebbian synapses, log-odds readout | 600-trial cue streams with 2-4 contingency changes (generating probabilities; correct within RMSE 0.2) | running base rate | Rescorla-Wagner |
| `forecast_short_cycle_quantile` 1.0.0 (L3) | the seasonal genome's method with a 2-17 scan folded to the fundamental cycle | Uber 2015 and bank daily series, short F_S >= 0.8, horizon 14 (recorded continuation) | repeat the last cycle | the seasonal genome, unchanged |
| `meta_workspace_arbitration` 1.0.0 (L5) | three forecasters compete on held-back loss; the best verified answer is broadcast | mixed M4 Weekly and daily requests (recorded continuation) | always the damped trend | the static seasonality router |

## Development results (seeds 0-9; not part of the rule)

Wins-losses-ties with the sign-test p; quality and seconds are candidate / baseline / competitor.

| Family | vs baseline | vs competitor | Mean quality | Median s |
|---|---|---|---|---|
| probabilistic_program_exact | 10-0-0 (0.001) | 10-0-0 (0.001) | -0.000 / -0.046 / -0.005 | 0.0014 / 0.0034 / 0.0258 |
| simulation_causal_twin | 10-0-0 (0.001) | 5-5-0 (0.623) | -0.048 / -0.358 / -0.059 | 0.0043 / 0.0010 / 0.0010 |
| collective_immune_tolerance | 8-2-0 (0.055) | 9-1-0 (0.011) | -0.055 / -0.147 / -0.206 | 0.0028 / 0.0004 / 0.0027 |
| micro_hebbian_decay | 10-0-0 (0.001) | 8-2-0 (0.055) | -0.029 / -0.071 / -0.034 | 0.0103 / 0.0003 / 0.0049 |
| forecast_short_cycle_quantile | 7-3-0 (0.172) | 2-0-8 (0.250) | -0.274 / -0.263 / -0.275 | 0.0057 / 0.0006 / 0.0055 |
| meta_workspace_arbitration | 6-1-3 (0.062) | 6-1-3 (0.062) | -2.459 / -2.132 / -2.132 | 0.2189 / 0.0106 / 0.0155 |

**Predictions.** The probabilistic program and the microcircuit are DEFAULT. The twin and the workspace cost more than 1.25x their competitors, so each is DEFAULT only on significantly better quality and NICHE or lower otherwise. The short-cycle forecaster mostly ties the seasonal genome.

## Disclosures

- **Choices made after a development result (seeds 0-9), before the lost run:** the microcircuit's log-odds readout replaced a pooled one that lost to Rescorla-Wagner; the microcircuit's correctness threshold (0.2) and the immune genome's false-quarantine allowance (2%) were set; the workspace gained a fallback for short histories.
- **Reused data:** the Uber and bank records were held out by the P6 composition runs v3 and v5 (staffing plans) and read while the short-cycle genome was calibrated.
- **Simulated worlds:** the twin, immune and microcircuit benchmarks are seeded generators. A positive verdict says nothing yet about a real system.
- **The workspace verifier replays the arbitration with the workspace's own scoring function.** Only the winning answer is checked independently.
- **Scope:** the short-cycle pool has periods 7 and 14 only. The workspace competes three forecasters on one request; it is not an arbiter across tasks.

## What the outcome changes

- **DEFAULT or NICHE** makes a genome routable. It attaches nothing; attaching is the founder's decision.
- **Any other verdict** leaves it registered and unroutable, reported as prominently.
- **Short-cycle routing, decided now:** if `forecast_short_cycle_quantile` is DEFAULT or NICHE, the forecast compositions send a counterindicated history with fundamental period 7 or 14 to it. Otherwise those periods stay refused. Every other period under 18 stays refused either way.
- **No retry and no redesign under this run id.**
