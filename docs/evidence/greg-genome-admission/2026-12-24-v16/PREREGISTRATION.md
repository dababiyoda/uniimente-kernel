# Genome admission v16: pre-registration (2026-12-24)

**Status:** pre-registered. This file and `diagnostics.py` are committed before `freeze.json`, and all of them before any
held-out instance is generated.

**Authorization and claim:** the founder, 2026-12-23: "Build the remaining coverage gaps, all of them". Board #96
comment 8013151062.

**Why:** `bandit_exact_dp` 1.0.0 and `meta_active_inference_learning` 1.0.1 accept up to 38 trials of two options. From
about 32, their answer was larger than a solver may return, so GREG got none. Version 1.1.0 of each writes the same plan
compactly and reads it with a stricter checker. A new version has no standing until it is measured.

## What is fixed before the run

| Item | Value |
|---|---|
| Run id | `2026-12-24-v16` |
| Held-out seeds (rule) | 13100-13129 (`--heldout-start 13100`) |
| Families | `bandit_exact_dp` 1.1.0, `meta_active_inference_learning` 1.1.0 |
| Rule, benchmark, competitors | unchanged from v15 |
| Smoke | `greg.cognition.cortex.reason` on seed 13100 for each family; a failure blocks DEFAULT |
| Code | the harness's import closure and all of `greg/cognition`, at the commit that adds `freeze.json` |
| Run | once, in a clean detached worktree at the freeze commit, pinned to one core, 1-minute load below 1.5 at the start. A crash is recorded, never retried |
| Proof of order | the freeze commit and the sha256 of `freeze.json` are posted on board #96 before the run. The commit is pushed later with the rest of the branch, because every push joins a two-day CI queue |

## Predictions

1. `bandit_exact_dp` 1.1.0: DEFAULT, 30-0 against both arms. It is an exact optimum; a loss would be a defect.
2. `meta_active_inference_learning` 1.1.0: DEFAULT, close to v15's 28-1-1 against its exact ablation.
3. Diagnostics, `same_policy`: identical plan and identical reward on all 20 comparisons with the v15 code.
4. Diagnostics, `long_plans`: both methods answer all 20 problems, checked, on the path a mission uses.

## Disclosures

1. **This run shows no new skill.** The decisions are meant to be the same; what changes is which of them arrive.
2. **The rule's problems are the ones v15 used in kind** (two options and 18-24 trials, three and 12-14). The longer
   plans are measured only by the diagnostics, which are not inputs to the rule.
3. **A smoke run of the diagnostics on development seeds 0-2** came first: identical plans on 4 of 4, answers on 6 of 6.
4. **Synthetic only.** True rates are drawn from the declared priors. No verdict here speaks about a natural workload.

## What the outcome changes

- **DEFAULT or NICHE:** the method becomes routable at 1.1.0. Nothing is attached; attaching is the founder's.
- **Anything else:** it is excluded from routing and reported as prominently.
- **A difference in `same_policy` or a missing answer in `long_plans`** is a defect in 1.1.0, whatever the rule says.
- **No retry and no redesign under this run id.**
