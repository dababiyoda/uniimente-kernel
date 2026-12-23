# Genome admission v15: pre-registration (2026-12-23)

**Status:** pre-registered. This file, `diagnostics.py`, `router.py` and `exploration/` are committed before
`freeze.json`, and all of them before any held-out instance is generated.

**Authorization and claim:** the founder, 2026-12-23: "Build the remaining coverage gaps, all of them complete". Seed
claim: board #96 comment 7995941899. The gaps are the ones v13's own diagnostics left open.

## What is fixed before the run

| Item | Value |
|---|---|
| Run id | `2026-12-23-v15` |
| Held-out seeds (rule) | 3100-3129 (`--heldout-start 3100`) |
| Families | `meta_active_inference_learning` 1.0.1, `bandit_exact_dp` 1.0.0, `bandit_gittins_next` 1.0.0, `meta_active_inference_probe` 1.0.0 |
| Rule | `RULE`, `decide()`, `COST_RATIO` 1.25 and `ALPHA` 0.05, unchanged |
| Smoke | `greg.cognition.cortex.reason` on seed 3100 for each family; a failure blocks DEFAULT |
| Code | the harness's import closure and all of `greg/cognition`, at the commit that adds `freeze.json` |
| Run | once, in a clean detached worktree at the freeze commit, pinned to one core, 1-minute load below 1.5 at the start. A crash is recorded, never retried |

Each competitor was chosen by one rule: the deployable alternative with the lowest mean development regret. All
development and exploration results, negatives first, are in `exploration/README.md`.

## Predictions

1. `meta_active_inference_learning` 1.0.1: DEFAULT. It differs from the admitted 1.0.0 in its verifier and bounds, not
   its policy.
2. `bandit_exact_dp`: DEFAULT with no loss. It is an exact optimum, so any loss would be a defect.
3. `bandit_gittins_next`: a clear win over greedy. The win over scaled EFE is uncertain (7-3 on development seeds).
4. `meta_active_inference_probe`: a clear win over greedy, its exact ablation. The win over information-directed sampling
   is uncertain (6-4 on development seeds), and it was picked as the best of 12 variants.

## Disclosures

1. **The next-action benchmark was replaced after a development look**, and the new one favours the candidates. The
   reasons and both sets of figures are in `exploration/README.md`.
2. **`bandit_exact_dp` against its competitor is close to a tautology.** It shows the optimum is computed correctly and
   within the latency bound, not that a new idea won. It matters for routing: without the verdict GREG would keep
   choosing the faster, worse policy.
3. **Compiler change in the same freeze.** A genome whose frozen run significantly beat another library genome, at the
   exact versions measured, is ranked before it. Before this, two DEFAULT genomes were ordered by latency, so the beaten
   one could be chosen.
4. **The option cap** of `bandit_gittins_next` was raised from 12 to 64 after the development run. No development
   output changes.
5. **Synthetic only.** True rates and causes are drawn from the declared priors. No verdict here speaks about a natural
   workload.

## Diagnostics (seeds 3200-3299; not inputs to the rule)

`diagnostics.py`: ten conditions of ten seeds, every arm on the same 200 recorded campaigns.

| Condition | Question |
|---|---|
| `index_short`, `index_long` | does the advantage depend on the pulls left? |
| `index_many_options` | does it hold at 16-24 options? |
| `index_overconfident_wrong_prior` | what does a confident, backwards prior cost? |
| `index_drifting_rates` | what happens when rates change and nobody says so? |
| `probe_short`, `probe_long` | does the information term pay at both ends? |
| `probe_no_cheap_probe` | does it still pay when no option is a deliberate informer? |
| `probe_true_cause_not_declared` | what happens when the truth is none of the declared hypotheses? |
| `probe_against_an_index` | does a Gittins index with matched means and variances lose when options share a cause? |

The smoke test (two seeds per condition in the namespace `smoke`) suggests the probe rule **loses to greedy** when the
true cause is not declared, and that Bayes-UCB beats the index under a wrong prior. Both are expected to appear.

`weight_1` and `weight_4` check the information weight. They cannot change it; a different weight needs a new version.

## Router test (seeds 3300-3539)

`router.py`: three or more arms go to knowledge gradient; otherwise v13's stump is unchanged. LIFT needs a significant
sign test **and** a lower mean regret than the best single method.

**Prediction: NO_LIFT.** Scored on v13's old exploration rows, this rule wins 28-12 but its mean regret is slightly
worse (0.000559 against 0.000552). It is run because it was claimed, and `bandit_exact_dp` makes it unnecessary inside
these bounds either way.

## What the outcome changes

- **DEFAULT or NICHE:** the genome becomes routable at that version. Nothing is attached; attaching is the founder's.
- **Anything else:** it is excluded from routing and reported as prominently.
- **No retry and no redesign under this run id.**
