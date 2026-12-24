# v15 exploration and development record

Everything looked at before the v15 freeze, negatives included. None of these streams is a benchmark seed.

| File | What it is |
|---|---|
| `independent_arms.py` | 12 problems, independent options. No log was kept; the figures below are from the run's output |
| `drifting_arms.py` | 16 problems whose rates drift. No log was kept |
| `shared_cause.py`, `shared_cause.*.log` | 20 problems, one hidden cause |
| `shared_cause_variants.py`, `shared_cause_variants.*.log` | 40 more problems, 12 variants of weight and information target |
| `dev.py`, `dev.*.log` | development seeds 0-9 of the three genomes, on the frozen benchmarks |
| `discarded_benchmark.*.log` | the same seeds on the first benchmark, which was discarded |

The scripts were renamed when archived (`ex.py` to `ex4.py`) and their imports changed to match. Nothing else changed.

**Independent options.** Mean regret per pull above the Gittins index: scaled expected free energy (EFE) 0.0011, knowledge
gradient 0.0042, log-scaled EFE 0.0070, Bayes-UCB 0.0110, unscaled EFE 0.0160, greedy 0.0223. Gittins was best on 12 of
12. The plan had been an online active-inference genome for this geometry; that hypothesis failed, and the index is the
genome instead.

**Drifting options.** Scaled EFE beat greedy, unscaled EFE and Thompson sampling, and lost narrowly to a Gittins index
with a drift-aware horizon on most problems. Negative.

**Shared hidden cause.** On the first 20 problems scaled EFE beat greedy, multi-step knowledge gradient and Thompson
sampling 20-0, and tied knowledge gradient (11 of 20) and information-directed sampling (12 of 20). On 40 more, the
variant with information about the *best option* and weight 2 sqrt(L) had the lowest mean regret (0.0493), against
0.0514 for information-directed sampling, 0.0518 for knowledge gradient and 0.0652 for greedy. It was picked as the best
of 12 variants, so those figures are optimistic.

**The discarded benchmark.** The first benchmark for the two next-action genomes scored one next pull and let a
competent policy finish the campaign. That policy explores on behalf of a rule that never does, so the gaps were small
and noisy: on development seeds the probe rule was 5-4 against greedy. It was replaced by closed-loop replay, where each
rule runs whole campaigns itself. **The change was made after seeing development results, and it favours the
candidates.** The reason is that a next-action rule is used repeatedly, so its own repeated use is what should be
scored. The solver rules did not change.

**Development seeds 0-9, frozen benchmarks** (mean regret per pull; the competitor is the alternative with the lowest):

| Genome | Candidate | Competitor | Others |
|---|---|---|---|
| `bandit_exact_dp` | 0 | EFE planner 0.00079 (10-0) | lookahead 0.00120, knowledge gradient 0.00167, greedy 0.00282 |
| `bandit_gittins_next` | 0.05803 | scaled EFE 0.05890 (7-3) | Bayes-UCB 0.06103, knowledge gradient 0.06159, greedy 0.07569 |
| `meta_active_inference_probe` | 0.04947 | information-directed sampling 0.05092 (6-4) | knowledge gradient 0.05273, lookahead 0.05718, greedy 0.06288 |
