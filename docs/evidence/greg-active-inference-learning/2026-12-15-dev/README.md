# Active inference: where the epistemic term earns its place (development record, 2026-12-15)

Session `session_01KucyfnUWZ9nbVBojf8Q6CX`. Base: #196 line head `6cc647ac`. Board claim: #96 comment 7743491109.
**Development seeds 0-9 only.** No held-out seed was generated. Nothing here is an admission verdict.

## Why

Admission v10 recorded `meta_active_inference` 1.0.0 SUPERSEDED (0-24-6 against horizon-2 Bayesian decision theory,
its exact ablation without the epistemic term). The founder rejected reading that as a smaller Mind (board #96
comment 7743490772). The question became: on which geometry, if any, does active inference's epistemic term add
causal value?

## Every look, in order (all recorded, including the negatives)

| # | Geometry | Variant | Result on dev seeds 0-9 | Script |
|---|---|---|---|---|
| 1 | Known model, weak evidence: binary tests, error 0.25-0.40, cost 0.2-1.5 | EFE, epistemic weight 1 (v1.0) | **Loses** 0-10 to `bayes_lookahead2`; regret/L 0.0066 vs 0.0006 | `scripts/proto.py` |
| 2 | Same, error 0.30-0.42 | v1.0 | **Loses** 2-6-2; 0.0031 vs 0.0010 | `scripts/proto.py` |
| 3 | Same, error 0.20-0.35, cost 0.5-3 | v1.0 | **Loses** 0-9-1; 0.0109 vs 0.0006 | `scripts/proto.py` |
| 4 | v10's own regimes (sharp, noisy, graded) | epistemic term only at the planning frontier | **Loses** 1-8-1; 0.0303 vs 0.0028 | `scripts/proto2.py` |
| 5 | Look 1's weak-evidence generator | frontier-only | **Loses** 0-9-1; 0.0086 vs 0.0006 | `scripts/proto2.py` |
| 6 | Model to be learned: Beta-Bernoulli bandit, K 2-3, T 8-12 | EFE2 (reward/lam + information gain about the rate) | Beats greedy 10-0, knowledge gradient 7-2-1, ablation 2-1-7; all regrets tiny | `scripts/bandit.py` |
| 7 | Same, longer horizons (K=2: T 20-32; K=3: T 14-18) | EFE2 | Beats ablation **10-0**, greedy 10-0; knowledge gradient 5-5; lowest mean regret (0.0012 vs KG 0.0014, ablation 0.0018) | `scripts/bandit_long.py` |
| 8 | The genome's own generator (K=2: T 18-24; K=3: T 12-14) | `meta_active_inference_learning` 1.0.0 | Beats ablation **9-1**, baseline 10-0; knowledge gradient 4-6 head to head; lowest mean regret of all arms (0.00061 vs ablation 0.00101, KG 0.00112, greedy 0.00349); 10/10 verified | `scripts/dev.py` |

Looks 1-3 tested the hypothesis declared on #96 before any run (weak evidence makes horizon 2 myopic). It is
**refuted**. With a known model the expected-loss recursion already prices information exactly, and an information
bonus can only double-count it. Look 4-5 tested the obvious repair. It is also refuted.

Looks 6-8 moved to the geometry where the theory locates the term's value: the parameters themselves are unknown, so
a horizon-2 expected-reward planner truncates the value of learning them. There the term is causal: removing it
(the ablation) loses 9 of 10 dev instances.

## Disclosures

- Eight looks on dev seeds. The generator settings of looks 1-3 were chosen by hand, not tuned to a result. The
  genome's generator (look 8) was declared in its docstring before its run and differs from look 7's.
- The competitor rule (lowest mean dev regret among the competitors alone) was declared before look 8. The prototype
  predicted knowledge gradient; the rule on look 8 selected `bayes_lookahead2`. The genome records the rule's choice.
- Knowledge gradient wins 6 of 10 head to head while losing on mean regret: complementary errors, recorded as a
  composition candidate, not built.
- The benchmark is synthetic. Truth is exact (backward induction, checked against brute force in tests).

## What changed on GREG's path

- New Layer-5 family `meta_active_inference_learning` (`active_infer_explore`), registered VERIFIED and withheld
  like every non-seed family; attaching it is the founder's decision.
- `meta_active_inference` 1.0.0 is untouched; its v10 SUPERSEDED verdict stands.
- `cortex.meta.active_inference` now names both executors; `cortex.sequential.bandit` names the new one in its
  coverage (the drift test required the reconciliation).

## Next

Held-out admission: claim a run id and fresh seeds on #96, pre-register, freeze, run once under the unchanged RULE.
