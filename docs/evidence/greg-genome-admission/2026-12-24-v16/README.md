# Genome admission v16: results (run 2026-12-23, 23:52 UTC)

**Verdict:** `bandit_exact_dp` 1.1.0 and `meta_active_inference_learning` 1.1.0 are both **DEFAULT_FOR_GEOMETRY** under
the unchanged RULE. Nothing is attached; attaching is the founder's decision.

**No new skill was shown.** Both versions make the same decisions as before. What changed is that long plans now arrive.

## Run record

| Item | Value |
|---|---|
| Pre-registration | committed in `73f0c0c2`, claim on board #96 comment 8013151062 |
| Freeze | `2514f8a9`; the sha256 of `freeze.json` was posted in board #96 comment 8013525199 at 23:49:39 UTC, before the run |
| Run | once, 23:52:34-23:52:58 UTC, clean detached worktree at the freeze commit, one core, load 1.49 at the start |
| Seeds | rule 13100-13129; diagnostics 13200-13229 |
| Deviations | none |

The freeze commit was still local when the run started, as the pre-registration says. The posted hash is the only outside
proof of the order.

## Rule run (`results.json`)

Quality is minus the mean regret per pull. All 60 candidate answers passed their verifier. The 120 baseline and
competitor answers were scored by the same benchmark, not verified.

| Family | Candidate regret | Competitor regret | Vs greedy | Vs competitor | Candidate / competitor median s |
|---|---|---|---|---|---|
| `bandit_exact_dp` 1.1.0 | 0 | 0.00087 | 30-0 | 30-0 against the expected-free-energy planner | 0.046 / 0.102 |
| `meta_active_inference_learning` 1.1.0 | 0.00068 | 0.00106 | 30-0 | 26-3-1 (p = 8e-6) against its exact ablation | 0.069 / 0.013 |

- **All three losses came with three options.** There it won 6, lost 3 and tied 1, which is not significant (p = 0.25).
  With two options it won all 20.
- `bandit_exact_dp` is a computed optimum, so 30-0 is what a correct implementation must show.

## Predictions

| Predicted | Outcome |
|---|---|
| Exact planner DEFAULT, 30-0 against both | as predicted |
| Learning planner DEFAULT, close to v15's 28-1-1 | DEFAULT, but **26-3-1, lower than predicted**. Its decisions are unchanged, so the difference comes from the problems drawn |
| Same plan and reward as the v15 code on 20 comparisons | 20 of 20 |
| Both methods answer all 20 long problems, checked | 40 of 40 |

## Diagnostics (`diagnostics.json`, not inputs to the rule)

- **Long plans:** two options with 32-38 trials and three with 15-17. The largest answer was 99,730 bytes, 38% of what a
  solver may return.
- **Regret on those 20 problems:** exact planner 0, learning planner 0.00114, greedy 0.00424. Both beat greedy on all 20.

## Limits

- **The exact planner is at least as good as the learning planner on every problem both accept.** GREG should plan with
  it there.
- Synthetic problems only, with rates drawn from the declared priors. No natural workload was measured.
- The author of these genomes also designed the benchmark and ran it. No independent party has reproduced it.
- v15's findings about the two next-action methods stand; this run did not touch them.
- Memory use was not recorded in this run. It was measured afterwards on development problems:
  [memory of the trial-planning methods](../../greg-trial-planning-memory/2026-12-24/README.md).
- Added 2026-12-24: nothing in GREG asks for trial planning by itself. Once the founder attaches a method, a mission still
  has to ask for it.
