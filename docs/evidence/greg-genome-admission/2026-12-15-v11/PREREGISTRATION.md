# Genome admission v11: pre-registration (2026-12-15)

**Status:** pre-registered. This file is committed before `freeze.json`. Both are committed before any held-out instance is generated. The run refuses to report if any frozen input differs.

v11 admits one new family. It is the capability that the forecast compositions' seasonality refusal (#374) names as missing:

- **Family:** `forecast_seasonal_quantile` (`greg/cognition/genomes/forecasting_seasonal.py`).
- **Built by:** session `session_0174qtqgRsbJVdBkBitTyxkf`.
- **Stacked on:** #374 `ace142fc`, which is based on the integration line at `df4414ec`.
- **Development:** seeds 0-9 only.
- **Seed claim:** board #96, issuecomment-7721461460.

## What is fixed before the run

| Item | Value |
|---|---|
| Run id | `2026-12-15-v11` |
| Held-out seeds | 2100-2129 (`--heldout-start 2100`) |
| Family | `forecast_seasonal_quantile` 1.0.0 (new) |
| Rule | `RULE` verbatim and unchanged; `decide()`, `COST_RATIO` 1.25 and `ALPHA` 0.05 unchanged |
| Smoke | one canonical-path smoke on the first held-out seed. A failure blocks DEFAULT |
| Code | the harness's import closure and all of `greg/cognition`, hashed in the freeze at the commit that adds it |
| Run | once, in a clean detached worktree at the freeze commit. A crash is recorded and never retried |
| Machine | the run starts only when the 1-minute load is below 1.5. Start and end load are recorded |

**Why 2100-2129 are fresh:**
- No genome-admission freeze or operation freeze uses them; the spent set is 1000-1929, 2600-2629, 5001-5040 and 5920-5949.
- They are not P8-reserved (7000-9199).
- No record in `docs/evidence/greg-data-exposure-ledger.json` covers them.
- 2000-2009, the nearest range used on the board (#189's holdout, a different generator), is avoided.
- The harness also checks data identities, not seed numbers. Each seed draws pool position `seed × 7919 mod 1260`, which is a bijection on residues mod 1260. Seeds 2100-2129 take residues 840-869. No development, spent or P8-cycle seed lands there. `tests/unit/test_greg_forecast_seasonal_genome.py` asserts `reused_instances(...) == {}` for this range.

## The family

| | |
|---|---|
| Native geometry | a univariate positive history whose strongest period (2-52, three full cycles in the last 260 values) has adjusted seasonal strength F_S >= 0.9. This is exactly the geometry the composition screen refuses |
| Candidate | period by adjusted F_S; log seasonal indices from a centred moving average; damped Holt (the admitted genome's grid and smoother) on the seasonally adjusted series, re-seasoned; rolling-origin empirical log-ratio quantiles of this same procedure |
| Verifier | independent: its own period scan and decomposition (explicit window sums), its own damped-trend recursion, grid-selection check, and every point and quantile recomputed |
| Benchmark | (M4 Weekly admission series, origin) pairs. The 118 reserved Micro/Industry series are excluded. Origins are every 13th value back from the end of each training split, with at least 80 values before the origin and F_S >= 0.9 before it: 1,260 identities over 40 series. Truth is the next 13 recorded weeks, always **inside the training split**; no instance reads a test split |
| Score | the damped-trend genome's own negative mean scaled pinball loss over 7 levels and 13 horizons |
| Baseline | repeat the last cycle, with Gaussian quantiles from the seasonal differences, widening per cycle |
| Competitor | the admitted damped-trend genome `solver.forecast.damped_trend_quantiles` 1.1.0, unchanged. This is the method a chain would use if the screen did not refuse |
| Dev result (seeds 0-9, not part of the rule) | vs baseline 9-1-0 (p 0.011); vs competitor 9-1-0 (p 0.011); mean quality -0.272 / -0.771 / -0.931 (candidate / baseline / competitor); median s 0.027 / 0.004 / 0.010. It would be DEFAULT_FOR_GEOMETRY on quality, at 2.7x the competitor's latency. The run was repeated at `e6d7b95e` (after the tie rule) with identical numbers |

## Disclosures (part of this pre-registration)

**Scope the benchmark can support.** 1,256 of the 1,260 identities have a strongest period of 35-52; the other 4 are 18-34. A verdict therefore speaks for long periods in weekly data. It says nothing about short cycles such as a 7-day week in daily data, the shape of the 2026-11-22 rehearsal.
- I tried a real short-period slice before choosing the pool: daily series from the repo's Uber NYC 2015 and bank call-centre data (323 series). Only 18 (series, origin) identities reached F_S >= 0.9, too few for 30 held-out seeds.
- Those data were also held out by the F6 and F8 composition evaluations.
- The routing step after this admission sends only histories whose period lies in the measured range (18-52) to this genome. Shorter periods keep the refusal, and it names the missing capability.

**Data this session has seen.**
- **From #374's calibration:** the 13-week test splits of all 359 M4 Weekly series, including the reserved ones. It compared the damped-trend genome with repeating the last cycle.
- **What this benchmark reads:** only training splits, but of the same 40 series.
- **No candidate outcome was seen** on any non-development instance. The candidate did not exist when the test splits were read.

**Changes after a development result was seen:**
- **The tie rule:** the strongest period became the shortest one within 1e-9 of the best. It is not a tuning change. The one-pass strength sum rounds exact multiples of a cycle (7, 14, 21) differently, so an exact weekly pattern read period 14. #374's own test caught this. The fix restores the shortest-cycle reading that #374 always meant.
- **The development run was repeated** at `e6d7b95e`, after the tie rule, with identical numbers. It is recorded again in `README.md` beside the held-out result.
- No generator, baseline, competitor, score, threshold or candidate parameter was changed after any development result.

**Competitor strength.** No seasonal competitor is available offline (statsforecast ETS/TBATS is not installed in the worker's environment). The competitor is therefore the non-seasonal method GREG already has. A DEFAULT verdict means "better than what a chain would otherwise run on this geometry", not "better than the best seasonal method".

## What the outcome changes, and what it cannot

- **DEFAULT or NICHE** makes the genome routable at 1.0.0. It attaches nothing; attaching `cognition.forecast_seasonal_quantile` is the founder's decision.
- **SUPERSEDED, EXPERIMENTAL or REJECTED** excludes the genome from routing. The chains keep refusing, and the result is reported as prominently.
- **No retry and no redesign under this run id.**
- **Real data, one domain:** M4 Weekly only. No authority is created.
