# Genome admission v11: the coverage-gap wave (2026-12-18)

**What it shows:** five genomes are admitted DEFAULT_FOR_GEOMETRY and three remain EXPERIMENTAL. Four of the five fill
coverage items that had no admitted genome: type-level guarantees, bounded membranes, ecological dynamics and robust
forecasting. The fifth is robust tube MPC, which version 1.1.0 lifts from EXPERIMENTAL to DEFAULT. Three of the four
version bumps did not deliver their predicted gain on held-out seeds.

- Pre-registration: [`PREREGISTRATION.md`](PREREGISTRATION.md), committed at `c846225a`, before the freeze.
- Freeze: [`freeze.json`](freeze.json), committed at `fe42824b`, before any held-out instance existed.
- Run: once, in a clean detached worktree at `fe42824b` (`source_dirty: []`), on held-out seeds 2100-2129. Start load
  0.23, end load 1.00, no other Python process. Log: [`run.log`](run.log). Results: [`results.json`](results.json).
- Recompute: `python -m greg.cognition.genomes.admission --recompute 2026-12-18-v11` re-derives every status: no
  mismatches.
- Seed claim: #96 issuecomment-7831140889.

## Verdicts

Records are wins-losses-ties over 30 held-out instances; quality is each family's native score (higher is better).

| Family | Verdict | vs baseline | vs competitor | Candidate (correct/wrong/abstain) | Mean quality: candidate / baseline / competitor | Median latency: candidate / competitor |
|---|---|---|---|---|---|---|
| `formal_type_infer` 1.0.0 | **DEFAULT** | 18-0-12 | 7-0-23 (p .008) | 30/0/0 | 1.000 / 0.150 / 0.883 | 1.9 ms / 0.42 ms |
| `develop_membranes` 1.0.0 | **DEFAULT** | 30-0-0 | 19-1-10 (p 2e-5) | 30/0/0 | 0.844 / 0.779 / 0.839 | 39 ms / 0.04 ms |
| `collective_ecology_dynamics` 1.0.0 | **DEFAULT** | 27-3-0 | 28-2-0 | 30/0/0 | 0.892 / 0.753 / 0.818 | 4.1 ms / 2.7 ms |
| `forecast_robust_median` 1.0.0 | **DEFAULT** | 27-3-0 | 15-15-0 (p .57) | 30/0/0 | -0.415 / -0.644 / -0.421 | 3.7 ms / 5.5 ms |
| `control_robust_tube` 1.1.0 | **DEFAULT** | 20-0-10 | 14-0-16 (p 6e-5) | 21/0/9 | 0.583 / 0.369 / 0.581 | 49 ms / 39 ms |
| `evo_ga_factored` 1.1.0 | EXPERIMENTAL | 16-11-3 (p .22) | 13-17-0 | 30/0/0 | 0.838 / 0.836 / 0.809 | 21 ms / 303 ms |
| `forecast_judgment_pool` 1.1.0 | EXPERIMENTAL | 7-6-17 (p .50) | 17-13-0 | 30/0/0 | -0.186 / -0.187 / -0.188 | 26 ms / 0.30 ms |
| `search_mcts` 1.1.0 | EXPERIMENTAL | 2-6-22 | 15-6-9 | 24/6/0 | 0.600 / 0.733 / 0.367 | 51 ms / 6.8 s |

Every canonical-path smoke returned `NONE` / `STRUCTURALLY_VERIFIED` with `authority_created: false`.

## How to read each result

- **`formal_type_infer`:** the candidate is always right; the monomorphic baseline is wrong on 11 of 30. Against the
  competitor it wins 7 and loses none: those are the instances where a compiler-style blame is not the minimal
  ill-typed subterm. **The competitor shares the candidate's unification engine**, so this result is about the
  certificate and minimal blame, not about inference.
- **`develop_membranes`:** DEFAULT on significantly better quality (19-1-10), but the margin is small (0.844 against
  0.839) and the candidate is about 1,000 times slower. **This does not support the bounded-permeability hypothesis.**
  On development data the gain came from one-way selective closure, and a one-way breaker matched the candidate on 9
  of 10 seeds. That ablation was not an arm of this run.
- **`collective_ecology_dynamics`:** the strongest result of the wave. It wins 28 of 30 against sliding-window UCB,
  the strongest of three adaptive allocators chosen by a rule declared before development. On development data only
  the crowding term mattered; the other mechanisms could be removed without loss. The world is a declared simulation.
- **`forecast_robust_median`:** it beats the naive baseline 27-3, ties the admitted `forecast_quantile` 15-15 and is
  faster, so it is DEFAULT on latency, not on quality. Its mean loss is slightly lower (-0.415 against -0.421). Both
  forecasters are now routable; neither is shown better than the other.
- **`control_robust_tube` 1.1.0:** the change predicted before implementation, affine disturbance feedback, held: it
  is never worse than open-loop min-max and better on 14 of 30. **It abstains on 9 of 30** (horizon times state size
  above 12, as 1.0.0 did). The nominal baseline gave 4 wrong answers.
- **`evo_ga_factored` 1.1.0:** the predicted significant gain over hill climbing did not appear (16-11-3, p .22).
  The memetic change did not lift it.
- **`forecast_judgment_pool` 1.1.0:** as predicted, the small losses against the mean became ties (17 of 30), but the
  pool is not better than the mean. It remains a calibration-neutral choice.
- **`search_mcts` 1.1.0:** the predicted direction failed. In the new world (one winning move) UCT loses 2-6 to flat
  Monte Carlo and gives 6 wrong answers against flat Monte Carlo's 8. It beats alpha-beta 15-6 only because alpha-beta
  runs out of time (19 wrong). The world change separated the methods, but not in UCT's favour.

## What changed in the repertoire

- **Before v11:** 64 admitted of 86 executable genomes (46 DEFAULT, 18 NICHE).
- **After v11:** 69 admitted of 90 (51 DEFAULT, 18 NICHE, 13 SUPERSEDED, 3 COMPOSITION_ONLY, 3 EXPERIMENTAL,
  2 REJECTED), per `docs/evidence/greg-mind-evidence-index.json`. None is attached; attaching is the founder's decision.
- The three EXPERIMENTAL genomes are excluded from routing. Their v7 and v8 records at 1.0.0 stay as written. Under the
  rule against repeated redesign there is no further version of these three in this wave.

## What this cannot show

- Every benchmark is synthetic (mathematical, or a declared simulated world). No verdict says anything about a natural
  workload or an external outcome.
- DEFAULT means routable on its geometry, not attached and not used by any founder mission.
