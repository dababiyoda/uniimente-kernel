# Genome admission v13: pre-registration (2026-12-15)

**Status:** pre-registered. This file and `diagnostics.py` are committed before `freeze.json`, and all three are
committed before any held-out instance is generated. The harness refuses to report if any frozen input differs.

**What v13 admits:** one family, `meta_active_inference_learning` 1.0.0. It was built after v10 recorded
`meta_active_inference` SUPERSEDED (0-24-6 against its own ablation on known-model diagnosis). The founder rejected
reading that result as a smaller Mind (board #96 comment 7743490772), which raised one question: on which geometry
does the epistemic term causally add value?

**Authorization and claim:** the founder's directive of 2026-12-15 (section III: "Proceed with preparing and
conducting the independently reviewed held-out admission experiment for meta_active_inference_learning"). The seed
claim is board #96 comment 7745183290, as corrected below.

**Naming:** "v13" continues the genome-admission series; v11 and v12 are other sessions' runs (#96). "freeze-v13" on
the board is the seed-genome namespace, not this.

## What is fixed before the run

| Item | Value |
|---|---|
| Run id | `2026-12-15-v13` |
| Held-out seeds (rule) | 2500-2529 (`--heldout-start 2500`) |
| Family | `meta_active_inference_learning` 1.0.0 only (`--only meta_active_inference_learning`) |
| Rule | `RULE` verbatim and unchanged; `decide()`, `COST_RATIO` 1.25 and `ALPHA` 0.05 unchanged |
| Baseline | greedy posterior mean (`baseline`) |
| Competitor | `bayes_lookahead2`: the exact ablation, horizon-2 expected reward without the epistemic term. It was selected by the rule declared before the dev run (lowest mean dev regret among the Bayesian competitors) |
| Smoke | one canonical-path smoke (`greg.cognition.cortex.reason`) on held-out seed 2500; a failure blocks DEFAULT |
| Code | the harness's import closure and all of `greg/cognition`, at the commit that adds `freeze.json`, hashed in it |
| Run | once, in a clean detached worktree at the freeze commit, pinned to one core. A crash is recorded, never retried |
| Machine | the run starts only when the 1-minute load is below 1.5; start and end load are recorded |

**Why 2500-2529 are fresh:** at commit `7049367f` the harness's `spent_seeds()` returns no seed in 2500-2529. The
range is not P8-reserved (7000-9199) and not development (0-9). No declared range in `docs/evidence` or the ledger
overlaps it. The harness re-checks spent seeds and reused instances at freeze time.

## Development result (seeds 0-9 only; not part of the rule)

Mean regret per pull:

| Arm | Mean regret / T |
|---|---|
| baseline (greedy) | 0.00349 |
| knowledge_gradient | 0.00112 |
| bayes_lookahead2 | 0.00101 |
| candidate | **0.00061** |

Head to head:
- the candidate beats the baseline 10-0 and its ablation 9-1;
- knowledge gradient beats the candidate 6-4 (seeds 0, 3, 4, 7, 8, 9), despite KG's higher mean regret.

All ten answers verify. The largest output is 66.5 kB; the slowest solve takes 0.16 s.

If held-out matches dev, the verdict is DEFAULT_FOR_GEOMETRY; it is not one until held-out shows it.

## Disclosures (part of this pre-registration)

1. **Eight development looks, negatives first.** All eight are recorded in
   `docs/evidence/greg-active-inference-learning/2026-12-15-dev/README.md`.
   - The hypothesis first declared was that weak evidence makes a horizon-2 planner myopic on a *known* model. It
     was refuted three times: 0-10, 2-6-2 and 0-9-1.
   - A variant that applied the term only at the planning frontier also lost: 1-8-1 and 0-9-1.
   - The model-learning geometry was found after those looks. That is a search across geometries, and this held-out
     run exists to test whether it generalises.
2. **The competitor prediction was wrong.** A scratch prototype (a different generator) predicted knowledge gradient
   as the competitor. The declared rule, applied to the genome's own dev run, picked `bayes_lookahead2` (0.00101
   against 0.00112). The genome follows the rule.
3. **The verifier was strengthened after the dev run** (commit `7049367f`), in answer to founder section VII.
   - The old verifier accepted 50 of 50 dev forgeries that kept the root action, changed a later one, and honestly
     recomputed the reward. The new check, `policy_follows_declared_rule_everywhere`, refuses 50 of 50.
   - It costs at most 0.17 s per verification, about one solve.
   - The solver, generator, baseline, competitor, parameters and score are unchanged since dev, and so is every
     candidate output on seeds 0-9. Only the verifier is stricter.
   - The harness counts a verifier failure against the candidate, so the change can only make admission harder.
4. **The competitor is an ablation.** A positive verdict means the epistemic term adds value over the same planner.
   It does not mean the candidate beats a structurally different method; the diagnostics below answer that.
5. **Truth is computed, under declared priors.** The quality figure is regret against the Bayes-optimal reward
   *under the declared priors*. It says nothing about whether priors describe real options (see diagnostics 8 and 9).

## Diagnostic contracts (seeds 2700-2799; not inputs to the rule)

`diagnostics.py`, committed here, defines ten conditions of ten seeds each in its own generator namespace
(`diag:v13`). It runs once, after the rule run, from the freeze commit, and refuses to overwrite `diagnostics.json`.

**Arms in every condition:**
- the candidate;
- greedy;
- Bayes-UCB (an exploration baseline, quantile 1 - 1/(t+1));
- knowledge gradient;
- `bayes_lookahead2`;
- exact finite-horizon DP, the Bayes-optimal policy itself, used as an operational competitor because it is cheap here.

**Thompson sampling is not run:** it is randomised, and its exact expected value would need numerical integration.
That is recorded as not run, not as a loss.

| # | Condition | Question it answers |
|---|---|---|
| 1 | short horizon (T 4-6) | is the term worth anything when little is left to learn? |
| 2 | long horizon (T 30-36) | does the term's lack of horizon scaling hurt where KG scales? |
| 3 | strong priors (20-40 pseudo-counts) | does it over-explore when little is uncertain? |
| 4 | weak priors (0.5 or 1) | is the gain largest where uncertainty is largest? |
| 5 | near-identical arms (means within 0.02) | does it waste pulls separating arms whose difference is worthless? |
| 6 | separated arms (0.1-0.3 against 0.7-0.9) | does it explore when the answer is obvious? |
| 7 | three arms (native) | the admission geometry, re-drawn |
| 8 | misspecified: truth from Beta(0.5, 0.5), not the declared prior | does it gain or lose when the prior is wrong? |
| 9 | misspecified: an overconfident prior (40 pseudo-counts) ranking the arms backwards | does the epistemic term recover faster than pure exploitation? |
| 10 | tight budget (candidate latency 0.05 s) | how often does it abstain, and which arms finish within 0.05 s? |

**Metrics, per arm and condition:**
- Bayes regret per pull, against exact DP;
- for conditions 8 and 9, the exact expected reward under the true rates and the shortfall to an oracle;
- wins, losses and ties head to head;
- worst-case regret;
- seconds, policy states and output bytes;
- for the candidate, verification seconds and any failed check.

**What the diagnostics can and cannot do:**
- They describe where the term pays. They cannot change the rule verdict.
- Any routing they suggest is a hypothesis for a later, separately pre-registered run.

## Composition test (seeds 2800-2859; pre-registered separately)

The founder asked about EFE and knowledge gradient (section VI), and the complementarity in the dev result points the
same way. That composition will be tested in its own pre-registration:
- **Composition rule:** chosen only on an exploration generator disjoint from every seed here.
- **Evaluation:** frozen, then evaluated on 2800-2859.
- **Comparison set:** the best single method, a static combination and the geometry-routed composition.

This file reserves the seeds only; it defines nothing about that test.

## Seed claim correction (made before any instance existed)

The board claim (7745183290) named 2530-2629 for diagnostics and 2630-2689 for composition. When this file was
written, `spent_seeds()` showed 2600-2629 already spent by the 2026-10-21 operations admission. Both ranges therefore
moved to the fresh blocks above. No instance from any of these ranges had been generated. The generator's smoke test
used the separate namespace `smoke`.

## What the outcome changes, and what it cannot

- **DEFAULT or NICHE:** the genome becomes routable at 1.0.0. That attaches nothing; attaching is the founder's
  decision.
- **SUPERSEDED, EXPERIMENTAL or REJECTED:** the genome is excluded from routing, and the verdict is reported as
  prominently as a positive one.
- **No retry and no redesign under this run id:** a losing candidate is preserved as it is. A successor gets a new
  version and a new run id.
- **Synthetic only:** no verdict says anything about a natural workload.
