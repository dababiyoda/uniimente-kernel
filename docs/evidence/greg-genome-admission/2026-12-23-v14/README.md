# Genome admission v14: results (2026-12-23)

**One run** at freeze commit `e9594e9c`, seeds 3030-3059, in a clean detached worktree pinned to CPU 0. `source_dirty` is `[]`; load was 1.24 at the start and 1.17 at the end, with no other Python process. Pre-registration, freeze and raw results were each pushed as they were made. **Five families are DEFAULT_FOR_GEOMETRY and one is NICHE_CAPABILITY.** Every canonical-path smoke returned `STRUCTURALLY_VERIFIED`. No answer was refuted by its own verifier.

Wins-losses-ties with the sign-test p; quality, seconds and wrong answers are candidate / baseline / competitor.

| Family | Verdict | vs baseline | vs competitor | Mean quality | Median s | Wrong |
|---|---|---|---|---|---|---|
| `probabilistic_program_exact` | DEFAULT | 30-0-0 (<1e-6) | 30-0-0 (<1e-6) | -0.000 / -0.047 / -0.006 | 0.0017 / 0.0040 / 0.0299 | 0 / 18 / 3 |
| `simulation_causal_twin` | **NICHE** | 27-3-0 (4e-6) | 17-13-0 (0.29) | -0.047 / -0.326 / -0.063 | 0.0044 / 0.0010 / 0.0010 | 1 / 26 / 6 |
| `collective_immune_tolerance` | DEFAULT | 30-0-0 (<1e-6) | 29-1-0 (<1e-6) | -0.048 / -0.184 / -0.201 | 0.0027 / 0.0005 / 0.0027 | 2 / 28 / 28 |
| `micro_hebbian_decay` | DEFAULT | 30-0-0 (<1e-6) | 26-4-0 (3e-5) | -0.029 / -0.075 / -0.032 | 0.0103 / 0.0003 / 0.0050 | 1 / 30 / 6 |
| `forecast_short_cycle_quantile` | DEFAULT | 24-6-0 (0.0007) | 8-1-21 (0.02) | -0.169 / -0.201 / see below | 0.0090 / 0.0008 / 0.0088 | 0 / 0 / 0 |
| `meta_workspace_arbitration` | DEFAULT | 11-3-16 (0.029) | 11-3-16 (0.029) | -0.465 / -0.473 / -0.473 | 0.0696 / 0.0084 / 0.0118 | 0 / 0 / 0 |

## Read these verdicts narrowly

- **The causal twin did not beat the standard estimator.** It is right more often (1 wrong against 6), but not significantly better pair by pair, and it costs 4.4x as much. The lost run `2026-12-16-v12` had put it at 21-9 and DEFAULT. This run is the only evidence, and it does not support that.
- **The short-cycle forecaster is a coverage gain, not a better method.** Five of its 8 wins are instances where the seasonal genome abstained (which also makes that arm's mean meaningless, -166,667). Where both answered, it is 3-1 with 21 ties. Periods: 7 (22 instances) and 14 (8), on two daily datasets.
- **Workspace arbitration gains little on average** (-0.465 against -0.473) and costs 5.9x the router. The router and the default forecaster scored alike on this draw, because few histories crossed its thresholds. It competes three forecasters on one request; it does not arbitrate across tasks.
- **Twin, immune and microcircuit** were measured on simulated worlds. Nothing here says how they do on a real system. Nothing in GREG acts on the immune genome's recommendations.
- **The probabilistic program** is exact by construction; its result shows that sampling is not needed at this size, not that the programs describe the world.

## What changed after the result

The pre-registered routing rule applies: the forecast compositions send a counterindicated history with fundamental period 7 or 14 to `cognition.forecast_short_cycle_quantile`. Every other period under 18 stays refused. No genome, generator, score, baseline or competitor was edited. Nothing is attached: attaching is the founder's decision.

## Two verifiers made stricter after the run (disclosed)

The repository's corruption test (`tests/unit/test_genomes_library.py`) changes each field of an answer and requires the verifier to refuse it. It found fields that two verifiers did not check:
- **`micro_hebbian_decay`:** the verifier recomputed every 25th prediction and never the unit counts. It now recomputes every prediction and both counts.
- **`simulation_causal_twin`:** the verifier did not compare the intervention echoed in the answer with the one requested. It now does.

No solver, benchmark, score, baseline or competitor changed, so the versions stay. Re-running all 30 held-out seeds with the stricter verifiers reproduces every recorded quality and category in all three arms, and refutes no answer. The verdicts therefore stand.

## A reservation the pre-registration missed (disclosed)

`PREREGISTRATION.md` says no other range covers seeds 3030-3059. That was wrong. Three earlier P8 design pilots had declared 3000-3999 as their review seeds, and two of their tests failed on this branch until the overlap was recorded.
- **No data was shared.** A seed is only a number, and each family draws its own problems from it. The pilots tuned `develop_constraint_release`, `collective_immune` and `develop_repair`. None of the six v14 families is one of those, and no v14 generator reads their problems.
- **What changed:** `tests/p8_pilot_seeds.py` (written on #437, taken here unchanged) names every later run that reused a pilot seed, so an unlisted overlap still fails. The pilots' own guards stay strict and still refuse those seeds.
- **How it was missed:** the freshness check compared against admission freezes, P8's 7000-9199 reservation and the board's claims, not against the pilots' declared ranges.
