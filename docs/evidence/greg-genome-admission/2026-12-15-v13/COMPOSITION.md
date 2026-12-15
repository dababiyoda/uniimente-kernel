# EFE / knowledge-gradient composition: pre-registration (2026-12-15)

**Status:** pre-registered. `composition.py` is committed before its fit is run. `fit.json` is committed before the
held-out evaluation is run. The evaluation runs once.

## Why this test exists

In development (seeds 0-9) the two methods split the seeds:
- the candidate (`meta_active_inference_learning`) had the lowest mean regret;
- knowledge gradient beat it head to head 6-4.

This test asks two things (founder 2026-12-15, sections VI and X):
- whether routing between them by problem geometry beats the best single method;
- whether a static combination does.

Verified Polyintelligence Lift counts only a held-out win over the strongest single method.

## Arms

| Arm | What it is | Fitted on |
|---|---|---|
| best single | the single method with the lowest mean exploration regret, out of: candidate, knowledge gradient, `bayes_lookahead2`, greedy, Bayes-UCB | exploration only |
| static combination (`majority`) | at each state, the candidate's action, unless KG and `bayes_lookahead2` agree on a different arm | nothing |
| geometry-routed (`routed`) | per instance, the candidate or KG, chosen by one feature and one threshold (a stump). The feature is one of horizon, arm count, prior mass, prior mean gap, or pulls per unit of prior mass. The stump chosen is the one with the lowest mean exploration regret | exploration only |

**Not built here:**
- **Evidence-adaptive composition,** which learns from outcomes during deployment. It needs settled outcomes, and the
  conditional competence memory work (section IX) owns that.
- **A developmental acquisition workflow.**

Both are recorded as not run, not as losses.

## Data

- **Exploration:** generator namespace `explore:v13`, seeds 0-179, nine conditions with 20 seeds each.
- **Held-out:** namespace `comp:v13`, seeds 2800-2859, the same nine conditions with 6-7 seeds each.
- **Conditions:** those of `diagnostics.py`, except tight budget.
- **Truth:** regret per pull against exact DP under the declared priors. The misspecified conditions are also scored
  under their true rates; those scores are reported only.

## Decision rule, fixed now

- **Lift for an arm:** more wins than losses against the best single method, with a one-sided exact sign test
  p < 0.05 over the 60 held-out instances, ties excluded.
- **Who decides what:** the best single method and the stump are whatever `fit.json` says. Nothing is chosen after
  held-out data exists.
- **Reporting:**
  - mean regret, wins, losses and ties for every arm;
  - which method the router picked on each instance;
  - seconds per arm.
- **Wrong answers:** each arm's output is a policy table expanded over every reachable state, so wrong answers cannot
  arise as they can in a scored genome. A crash is recorded as a loss.

## What it can and cannot show

**A lift:** the geometry-routed composition earns a place in the Competency Compiler's routing for this geometry. The
next step is a candidate for a genome or recipe; nothing is attached.

**No lift:** the complementarity seen in development was noise, or it did not transfer through this stump. The result
is kept, and a different router needs a new identity and a new range.

**Scope:** synthetic only.
