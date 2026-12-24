# Genome admission v13: results (run 2026-12-16)

**Verdict:** `meta_active_inference_learning` 1.0.0 is **DEFAULT_FOR_GEOMETRY** under the unchanged RULE.

**The strongest negative finding** (diagnostic, not a rule input): exact finite-horizon DP is cheap at every problem
size this genome accepts. DP is Bayes-optimal, so it matches or beats the candidate on every diagnostic instance.

**Consequence:** for the full-policy output this genome produces, the routed method for this geometry should be exact
DP, not this genome. The epistemic term still has a place, described under "What this means" below.

## Run record

**Inputs and timeline:**
- Pre-registered at `4e38d8b1`, with the composition test at `fadba2c0`.
- Composition fitted at `80aabed6`.
- Frozen at `08be437c`.
- Run once on 2026-12-16 at about 15:43Z, in a clean detached worktree at the freeze commit, pinned to one core.
  `source_dirty` was empty and the host load was 0.25 at the start.
- Run on seeds 2500-2529. Nobody objected in the window (board #96, 18:20-18:50Z, 2026-12-15).

**Process notes:**
- The 21 hours between the window and the freeze were idle time. No input changed in that interval.
- The seed ranges for diagnostics and composition moved off 2600-2629 before any instance existed, because those seeds
  were already spent (`PREREGISTRATION.md`).

## Rule run: seeds 2500-2529 (`results.json`)

| Arm | Correct | Wrong | Mean quality (minus regret per pull) | Median s |
|---|---|---|---|---|
| candidate (EFE, horizon 2) | 30 | 0 | -0.000653 | 0.054 |
| baseline (greedy) | 30 | 0 | -0.003608 | 0.003 |
| competitor (`bayes_lookahead2`, the exact ablation) | 30 | 0 | -0.001026 | 0.010 |

**Head to head:**

| Comparison | All 30 seeds | Two arms (20 seeds) | Three arms (10 seeds) |
|---|---|---|---|
| candidate vs baseline | 30-0 (p ≈ 1e-9) | 20-0 | 10-0 |
| candidate vs competitor | 25-2-3 (p = 3e-6) | 20-0 | 5-2-3 (p = 0.23, not significant) |

**Cost:** the candidate is 5.6x slower than the competitor. That is allowed because its advantage is significant.

**Development replicated:** 10-0 and 9-1 on dev became 30-0 and 25-2-3 on held-out. The epistemic term adds value over
the same planner without it.

**Checks:**
- The canonical-path smoke passed (`STRUCTURALLY_VERIFIED`; the receipt is in `results.json`). It created no
  authority.
- All 30 candidate answers passed every check, including `policy_follows_declared_rule_everywhere`.

## Diagnostic contracts: seeds 2700-2799 (`diagnostics.json`; not rule inputs)

Ten seeds per condition. The first figure is mean Bayes regret per pull; **bold** marks the best deployable heuristic
(exact DP excluded).

| Condition | Candidate | Greedy | Bayes-UCB | KG | Lookahead-2 | Exact DP | Candidate vs KG | Candidate vs L2 |
|---|---|---|---|---|---|---|---|---|
| short horizon (T 4-6) | **0** | 0.00259 | 0.00201 | 0.00027 | **0** | 0 | 1-0 | 0-0 |
| long horizon (T 30-36) | **0.00127** | 0.00323 | 0.00259 | 0.00146 | 0.00165 | 0 | 4-6 | 10-0 |
| strong priors | **0.00000** | 0.00001 | 0.00006 | 0.00001 | 0.00001 | 0 | 4-1 | 2-2 |
| weak priors | **0.00101** | 0.00555 | 0.00495 | 0.00187 | 0.00187 | 0 | 6-4 | 10-0 |
| near-identical arms | **0.00071** | 0.00223 | 0.00224 | 0.00153 | 0.00104 | 0 | 7-3 | 10-0 |
| separated arms | **0.00016** | 0.00060 | 0.00085 | 0.00019 | 0.00028 | 0 | 5-4 | 9-0 |
| three arms (native) | 0.00087 | 0.00486 | 0.00463 | **0.00040** | 0.00167 | 0 | **2-8** | 10-0 |
| misspecified: Beta(0.5, 0.5) truth | **0.00086** | 0.00237 | 0.00253 | 0.00147 | 0.00120 | 0 | 3-7 | 10-0 |
| misspecified: overconfident, ranked backwards | 0 | 0 | 0 | 0 | 0 | 0 | 0-0 | 0-0 |
| tight budget (0.05 s) | **abstained 10/10** | 0.00334 | 0.00231 | 0.00233 | 0.00127 | 0 | n/a | n/a |

### True-rate shortfall per pull, against an oracle that knows the rates

| Arm | Beta(0.5, 0.5) truth | Overconfident prior |
|---|---|---|
| candidate | **0.0239** (best) | 0.4463 |
| exact DP | 0.0240 | 0.4463 |
| `bayes_lookahead2` | 0.0245 | 0.4463 |
| greedy | 0.0252 | 0.4463 |
| knowledge gradient | 0.0255 | 0.4463 |
| Bayes-UCB | 0.0265 | 0.4463 |

In the overconfident condition every arm, the candidate included, only ever exploited the arm the wrong prior
favoured.

### Cost

- **Exact DP:** at most 0.51 s at T 30-36, and at most 0.18 s with three arms. It finished within 0.05 s on 5 of the
  10 tight-budget instances.
- **Candidate:** at most 0.87 s at T 30-36, and at most 0.09 s with three arms.
- **Verification of the candidate:** mean 0.12 s, at most 1.09 s.
- **Largest output:** 390 kB.
- **No candidate answer failed a check.**

### What the diagnostics say

1. **The epistemic term pays wherever uncertainty about the model matters:**
   - weak priors, near-identical arms, separated arms and long horizons, by 9-0 to 10-0 against the same planner
     without the term;
   - under the uninformative-truth misspecification it had the smallest true-rate shortfall of every arm, DP
     included. That is a small but real robustness gain: 0.0239 against DP's 0.0240.
2. **It does not pay where nothing remains to learn.** That covers short horizons and strong priors, where all arms
   tie.
3. **It cannot rescue an overconfident, wrong prior.** Under the 40-pseudo-count backwards prior no Bayesian arm
   explores, this one included, and all lose 0.45 per pull. The epistemic term values information *under the prior*.
   A prior that claims certainty makes information worthless to it. **This is the declared counter-indication
   ("the declared priors are trusted"), now measured.**
4. **Knowledge gradient beat it** with three arms (8-2), on long horizons (6-4) and on the uninformative-truth
   condition (7-3). This is the geometry the composition test was built for.
5. **Exact DP dominates every heuristic** on Bayes regret at every size the genome accepts, and it is cheap. **This is
   the decisive adverse fact.** The candidate expands every reachable state, as DP does, but costs more per state. As
   a full-policy generator it therefore has no advantage over DP inside its own bounds.
6. **The latency budget is a real limit.** At a 0.05 s budget the candidate abstained on 10 of 10 instances, as its
   contract says it should (UNKNOWN, no partial policy).

## Composition test: seeds 2800-2859 (`evaluation.json`)

- **Best single:** the candidate, chosen by the fit.
- **Router (`fit.json`):** horizon > 24 goes to knowledge gradient, everything else to the candidate. On held-out it
  picked the candidate 53 times and KG 7 times.

| Arm | Wins-losses-ties vs candidate | One-sided p | Mean regret per pull | Pre-registered lift |
|---|---|---|---|---|
| geometry-routed | 6-1-53 | 0.0625 | 0.000440 (24% lower) | **no** |
| static majority | 41-0-19 | 4.5e-13 | 0.000580 (0.4% lower) | **yes, but negligible** |

**The majority result needs care.** It meets the declared lift criterion, but the mean gain is 2.6e-6 per pull (at
most 1.6e-5), and it costs 25% more time (0.15 s against 0.12 s). It is a lift in significance, not in size. Under
Verified Polyintelligence Lift, which nets cost, it should not be counted as material.

**The routed composition missed significance.** Its gain is larger in size, but it touched only 7 instances. A router
that also sends three-arm problems to KG is the obvious successor, as the diagnostics show. It needs a new identity
and a new seed range. It is not a retry of this one.

## What this means

**What the term establishes.** Active inference's epistemic term now has a held-out, independently verified geometry
where it causally adds value: learning which of several options works while earning from them. That answers the
founder's question of 2026-12-15 about where the mechanism earns its place.

**Where its value can actually lie.** Exact DP shows that, inside the current bounds, the full-policy form of the
mechanism is dominated. The genome's value must therefore lie where DP cannot go:
- **many arms or long horizons,** where the count-state space exceeds what DP can enumerate;
- **online use,** where only the next action is needed and the planner looks two steps ahead instead of solving the
  whole tree.

The current genome refuses both. That is the next decisive experiment:
- an online, one-action mode of the same candidate;
- measured against DP where DP is feasible, and against KG and Thompson sampling beyond it;
- under its own pre-registration and fresh seeds.

**Routing recommendation (for the founder; nothing is attached):**
- **Inside the genome's bounds:** exact DP.
- **The epistemic genome:** keep it admitted (DEFAULT_FOR_GEOMETRY under the rule) as the default only where DP is
  infeasible.
- **KG:** prefer it for three-arm and long-horizon cases, until a successor router is tested.

**Status of the work:**
- **What is not yet done:** making exact DP a routable genome. It needs its own admission.
- **What is not claimed:** attachment, live use and any natural workload. VEPMC stays 0.

## Erratum, 2026-12-16: verifier 1.0.1, found by CI after the run

**What CI found:** CI's single-leaf corruption audit (`test_genomes_library.py`, job 9) found that 1.0.0's rule
check accepted one kind of altered answer. The alteration swaps the chosen arm at a state where two arms tie exactly.
- The reward of the altered answer is unchanged, so the action still maximises expected free energy.
- It breaks the declared tie rule (lowest arm index).

**The fix (1.0.1):** the verifier now also refuses an action when a lower-index arm ties it exactly in the verifier's
own arithmetic. A regression test fails on 1.0.0 and passes on 1.0.1.

**Effect on honest answers:** none is newly refused. The solver and every output are unchanged. All 130 answers on
seeds 0-9, 2500-2529 and 2700-2789 pass 1.0.1's checks.

**What the verdict covers:** the v13 verdict stands as measured, and it is bound to 1.0.0's code. 1.0.1 changes only
the verifier, but it is a different version. Under the closure-binding rule it needs its own admission on fresh seeds
before it is routed. That run is recorded as open, not done.

## Note, 2026-12-24: memory was not recorded

The founder's directive of 2026-12-15 asks for memory use beside quality and time. This run did not record it. It was
measured afterwards on development problems: [memory of the trial-planning methods](../../greg-trial-planning-memory/2026-12-24/README.md).
