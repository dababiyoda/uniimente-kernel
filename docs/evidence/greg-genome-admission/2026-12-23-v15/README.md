# Genome admission v15: results (run 2026-12-23)

**Verdict:** all four families are **DEFAULT_FOR_GEOMETRY** under the unchanged RULE. Nothing is attached; attaching is
the founder's decision.

**Weaknesses found (diagnostics, not rule inputs):**

- With few pulls left the probe rule is no better than greedy (4-4), and knowledge gradient is ahead 7-2 (p = 0.09, not
  significant on ten problems).
- When the true cause is none of the declared hypotheses, the probe rule has no measured edge over greedy (5-5).
- Under a confident, backwards prior the index loses to Bayes-UCB on all ten problems.
- The router test is **NO_LIFT**: choosing between methods by a rule was no better than the best single one.

## Run record

| Item | Value |
|---|---|
| Pre-registration | committed in `57c557ae`, claim on board #96 comment 7995941899 |
| Freeze | `886af7ae`, pushed to GitHub before any held-out instance was generated |
| Run | once, 15:01:10-15:02:04 UTC, clean detached worktree at the freeze commit, one core, load 0.88 at the start |
| Seeds | rule 3100-3129; diagnostics 3200-3299; router 3300-3539 |
| Deviations | none from the protocol. Found afterwards: seeds 3000-3999 had been declared by earlier P8 pilots for three other families. These four families had never drawn a problem from them, as the exposure ledger shows, so the problems were unseen |

## Rule run (`results.json`)

Quality is minus the mean regret per pull. All 120 candidate answers passed their verifier. The 240 baseline and
competitor answers were scored by the same benchmark, not verified.

| Family | Candidate regret | Competitor regret | Vs baseline | Vs competitor | Candidate / competitor median s |
|---|---|---|---|---|---|
| `bandit_exact_dp` 1.0.0 | 0 | 0.00057 | 30-0 | 30-0 against the expected-free-energy planner | 0.045 / 0.092 |
| `bandit_gittins_next` 1.0.0 | 0.05628 | 0.05762 | 30-0 | 22-8 (p = 0.008) against scaled expected free energy | 0.252 / 0.030 |
| `meta_active_inference_probe` 1.0.0 | 0.05360 | 0.05540 | 27-3 | 21-9 (p = 0.021) against information-directed sampling | 0.014 / 0.014 |
| `meta_active_inference_learning` 1.0.1 | 0.00068 | 0.00102 | 30-0 | 28-1-1 against its exact ablation | 0.088 / 0.019 |

The baseline is always greedy. For the probe rule greedy is also its exact ablation: the same rule without the
information term.

**How strong each result is:**

- `bandit_exact_dp` is a computed optimum, so 30-0 is what a correct implementation must show. It matters for routing:
  GREG now chooses the better plan. With two arms it was also faster on all 20 problems; with three arms it was slower on
  7 of 10.
- The gains over the strongest competitor are small: 2.3% less regret for the index and 3.2% for the probe rule.
- The index's gain is clear above six options (13-2) and not significant at six or fewer (9-6). It costs 8 times the
  competitor's latency.
- The probe rule's gain is clear above 40 pulls (9-2) and not significant below (12-7).
- The probe rule was picked as the best of 12 variants on development problems. These 30 problems played no part in
  that choice.

## Diagnostics (`diagnostics.json`; ten problems per condition)

Mean regret per pull; in brackets, the candidate's wins-losses against that arm. **Bold** marks the lowest.

| Index condition | Gittins | Greedy | Knowledge gradient | Scaled EFE | Bayes-UCB |
|---|---|---|---|---|---|
| few pulls left | **0.1119** | 0.1151 (8-2) | 0.1119 (4-4) | 0.1125 (8-1) | 0.1123 (6-3) |
| many pulls left | **0.0404** | 0.0666 (10-0) | 0.0447 (10-0) | 0.0422 (10-0) | 0.0453 (10-0) |
| 16-24 options | **0.0819** | 0.1016 (10-0) | 0.0876 (10-0) | 0.0822 (6-4) | 0.0890 (10-0) |
| confident, backwards prior | 0.3150 | 0.3175 (10-0) | 0.3152 (7-3) | 0.3160 (10-0) | **0.3113 (0-10)** |
| rates drift, undeclared | 0.0944 | 0.1084 (9-1) | 0.0970 (7-3) | 0.0979 (8-2) | **0.0921** (5-5) |

| Probe condition | Probe | Greedy | Knowledge gradient | Lookahead-2 | Information-directed |
|---|---|---|---|---|---|
| few pulls left | 0.0968 | 0.0959 (4-4) | **0.0940 (2-7)** | 0.0946 (3-5) | 0.1006 (8-2) |
| many pulls left | **0.0263** | 0.0360 (10-0) | 0.0281 (8-2) | 0.0326 (9-1) | 0.0271 (6-4) |
| no cheap informer | **0.0557** | 0.0755 (10-0) | 0.0579 (7-3) | 0.0670 (9-1) | 0.0581 (9-1) |
| true cause not declared | 0.0569 | 0.0581 (5-5) | 0.0565 (5-5) | **0.0554** (4-6) | 0.0584 (7-3) |
| against an index | **0.0500** | 0.0676 (9-1) | 0.0550 (9-1) | 0.0618 (8-2) | 0.0521 (8-2) |

- In the last row a Gittins index given matched means and variances loses 0-10 (0.0659). It cannot see that options
  share a cause; the probe rule can.
- Half the information weight had lower mean regret in two conditions (few pulls left, 0.0951; cause not declared,
  0.0532). Ten problems do not settle it, and the weight does not change under this version.

**One smoke-test expectation did not appear:** the probe rule was expected to lose to greedy when the true cause is not
declared. It drew 5-5.

## Router test (`router.json`): NO_LIFT, as predicted

The rule sends problems with three or more arms to knowledge gradient. Over 240 fresh problems it won 29, lost 25 and
tied 186 against the best single method (p = 0.34), and its mean regret was higher (0.000520 against 0.000496). v13's
suggestion that knowledge gradient should take over at three arms did not replicate.

## Which method GREG should use

| Problem | Method |
|---|---|
| Whole policy, inside the exact planner's bounds | `bandit_exact_dp` |
| Next action, independent options, up to 200 pulls left | `bandit_gittins_next` |
| Next action, options that share a hidden cause | `meta_active_inference_probe`, except with few pulls left |

The last exception is a finding, not code: the compiler does not read the pulls left when it ranks methods.

## Limits

- **The benchmark of both next-action genomes was replaced after a development look, and the new one favours them.** The
  figures from both are in `exploration/README.md`. The replacement was made before the freeze.
- `bandit_exact_dp` accepts two-arm problems that it cannot deliver. From about 32 pulls its answer exceeds GREG's 256 KiB
  limit, and GREG abstains (reproduced at 38 pulls). Its declared bound is therefore too wide.
- Its verifier accepts a policy key written with non-ASCII digits. The solver never writes one.
- An integer too large for a float raises an error instead of a refusal. `calculate` does the same, so this is a defect
  of the cognition entry and not only of these genomes.
- The last three were found by a review after the run. Fixing them changes the admitted code, so they wait for 1.0.1 and
  its own admission.
- Synthetic problems only, with rates and causes drawn from the declared priors. No natural workload was measured.
- The author of these genomes also designed the benchmark and ran it. No independent party has reproduced it.
- Memory use was not recorded in this run. It was measured afterwards on development problems:
  [memory of the trial-planning methods](../../greg-trial-planning-memory/2026-12-24/README.md).
- Added 2026-12-24: nothing in GREG asks for trial planning by itself. Once the founder attaches a method, a mission still
  has to ask for it.
