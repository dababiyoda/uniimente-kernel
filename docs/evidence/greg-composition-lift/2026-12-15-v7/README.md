# P6 v7: F9, GREG lays its own Canonical CI runs onto K runners — pre-registered, frozen, held-out pending

**Status:** frozen. The held-out items are the first 30 usable Canonical CI runs created **after** the commit that adds `cortex/evaluation/composition_lift/freeze-v7.json`; none existed when it was committed. No verdict yet.

- **Pre-registration:** `cortex/evaluation/composition_lift/prereg-v7.json` (passes `vpl_metrics.validate_preregistration`).
- **Runner:** `cortex/evaluation/composition_lift/run_v7.py`; the held-out run refuses when any frozen file or solver version differs.
- **Development data:** `cortex/evaluation/data/ci_jobs_dev.json.gz` (428 runs, 2026-11-05..12-14; first-party; rebuilt byte for byte by `build_ci_jobs.py`).

## Development looks (not a verdict)

- `development-select-v7.json`: static quantile chosen on the last 20 usable development runs: 0.6 (totals within 1%).
- `development-v7.json`: every arm on the same 40 items. Every arm decided every item.

| Arm | total realized makespan (s) |
|---|---:|
| hindsight optimum (bound) | 335,441 |
| practitioner: LPT on 20-run median | 353,896 |
| routed = static = compiled (`forecast_then_pack`, q 0.6) | 366,164 |
| constituent: pack_only (exact packing on last duration) | 366,409 |
| ablation: forecasts + LPT | 369,664 |
| constituent: forecast_only = round_robin | 427,278 |

Routed against pack_only: 15 wins, 14 losses, 11 ties (p = 0.5). Against LPT on medians: 8-20-12. **The expected held-out verdict is NO_LIFT**: on these durations a 20-run median predicts better than the forecasting genome's quantile, and exact packing on a noisier prediction does not recover the difference. The design was frozen as declared, not tuned to win.

## Known weakness, disclosed before the freeze

`forecast_only` deals jobs round-robin, so its plan never uses its forecasts and equals `round_robin`. The rule's best constituent is therefore `pack_only` in practice.

## What the run will add

`results-v7.json` here, the held-out and bridge extracts' digests, and the verdict against the rule as written.
