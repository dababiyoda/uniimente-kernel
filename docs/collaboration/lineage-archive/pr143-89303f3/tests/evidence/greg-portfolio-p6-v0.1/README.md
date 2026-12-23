# P6 composition: parallel formal-engine portfolio (frozen, then run)

Freeze committed before the run (`freeze.json`; an earlier freeze declared 60 items for a 90-item suite and was corrected before any result existed). Run with `python -m greg.cognition.portfolio run`.

## Frozen verdict: GAIN, as measured

Mean loss: static route 0.0858, portfolio 0.0402. Paired gain 0.0457, 95% CI [0.039, 0.052], relative 53%, no regressions, no hard failures, 90 items.

## Why it is not adopted

- The race winner was Z3 on 90 of 90 items. There was no portfolio diversity; the measured lift is the effect of answering with Z3 first.
- The static route is already a composition: CP-SAT answers and Z3 certifies optimality independently. A Z3-pinned answer carries no cross-engine certificate. The frozen loss scored correctness and time, not proof strength, so it rewarded a weaker proof delivered sooner.
- Post hoc (labelled, outside the declaration), scoring the portfolio at drain time, when both engines' answers exist: gain −0.0107, 95% CI [−0.0175, −0.0039]. At matched certificate strength the portfolio is slower, and it spends about 1.6x the compute.
- Correlated failure: no item defeated both engines. Engine latencies correlate at 0.50, which limits what any race between them can gain.

Decision: KEEP AS EVIDENCE, do not route through it. The P6 exit (net lift after overhead and correlated-failure analysis) is not met by this composition. The next candidate must keep the certificate: for example, answer early from the faster engine and mark the receipt provisional until the second engine corroborates. Any such design needs its own freeze, with proof strength in the loss.

Limits: container CPU, one run, synthetic one-machine schedules.
