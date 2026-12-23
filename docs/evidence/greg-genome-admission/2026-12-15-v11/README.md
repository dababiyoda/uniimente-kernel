# Genome admission v11: the seasonal forecaster (2026-12-15)

One new family. It is the capability that the forecast compositions' seasonality refusal (#374) names as missing. It was admitted once under the unchanged rule.

| Step | Commit |
|---|---|
| Pre-registered | `370db34d` |
| Frozen | `6f0c2f9f` |
| Run once | clean detached worktree at `6f0c2f9f`, pinned to one core, 2026-12-15, finished 03:42:35Z |

- **Run:**
  - source commit `6f0c2f9f`; source dirty: none;
  - freeze `sha256:f51d6bb9182b6586…`;
  - held-out seeds 2100-2129.
- **Host load:** 0.84 at the start and 0.96 at the end, 1-minute average. This is a diagnostic only.

| Family | Layer | Version | Status | Candidate correct/wrong/abstain | vs baseline W-L-T (p better) | vs competitor W-L-T (p better) | Mean quality (candidate / baseline / competitor) | Median s (candidate / baseline / competitor) | Canonical path |
|---|---|---|---|---|---|---|---|---|---|
| `forecast_seasonal_quantile` | 3 | 1.0.0 | **DEFAULT_FOR_GEOMETRY** | 30/0/0 | 25-5-0 (0.00016) | 29-1-0 (< 1e-6) | -0.356 / -0.953 / -1.015 | 0.0319 / 0.0039 / 0.0111 | STRUCTURALLY_VERIFIED |

Quality is the negative mean scaled pinball loss over 7 levels and 13 horizons; higher is better. Every held-out instance falls in the `year_period(35-52)` subregion.

**Development (seeds 0-9, before the freeze):** vs baseline 9-1-0, vs competitor 9-1-0. The run was repeated at `b3b2702f`, after the tie rule, with identical numbers.

## Reading

**DEFAULT, on quality.**
- The candidate beats repeating the last cycle 25-5 and the admitted damped-trend genome 29-1.
- Its mean loss is about a third of either arm's (0.356 against 0.953 and 1.015).
- It is 2.9x slower than the competitor (32 ms against 11 ms). The rule admits that because its quality edge is significant; DEFAULT does not require equal latency when quality is better.

**What this does not show:**
- **Short cycles.** All 30 held-out instances, like 1,256 of the 1,260 in the pool, have a strongest period of 35-52, the yearly cycle in weekly data. The verdict says nothing about a 7-day week in daily data. The routing that follows sends only measured periods (18-52) to this genome.
- **A seasonal competitor.** None is available offline. The competitor is the non-seasonal method a chain would otherwise run.
- **Data outside M4 Weekly.** The evidence comes from one domain.

**What changes:**
- `forecast_seasonal_quantile` 1.0.0 is admitted, routable, DEFAULT on its geometry.
- It is **not attached**; attaching `cognition.forecast_seasonal_quantile` is the founder's decision.
- No authority is created. VEPMC: 0.

Disclosures (data this session saw beforehand, the tie rule, and the rejected short-period slice) are in `PREREGISTRATION.md`.

## Code changes after the run (behaviour-neutral, disclosed)

- `forecasting_seasonal.py` no longer defines a module-level `LEVELS` alias for `forecasting.LEVELS`. The canonical-owner guard reserves that name for the autonomy ladder. The benchmark reads `forecasting.LEVELS` directly, so every instance, score and version is unchanged.
- Run `2026-12-18-v11` (#496) used the same seed integers, 2100-2129, for other families, three days after this freeze. Neither run drew the other's data. The freshness test here now compares against the freezes made before this one.
