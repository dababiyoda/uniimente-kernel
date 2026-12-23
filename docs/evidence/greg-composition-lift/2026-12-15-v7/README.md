# P6 v7: F9, GREG lays its own Canonical CI runs onto K runners (pre-registered, frozen, held-out: NO_LIFT)

**Verdict (held-out, run once on 2026-12-23): NO_LIFT.** The composed plan had a lower total than the best constituent, but the sign test did not pass. The pre-registered expectation was NO_LIFT.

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

## Held-out result

60 items: the first 30 usable runs created after the freeze (`ea0b222f`, 2026-12-15T03:33:58Z), each on 2 and 3 runners. Every arm decided every item; no plan was wrong and no arm fell back.

| Arm | total realized makespan (s) |
|---|---:|
| hindsight optimum (bound) | 621,567 |
| ablation: forecasts + LPT | 675,358 |
| practitioner: LPT on 20-run median | 675,794 |
| **routed = static = compiled (`forecast_then_pack`, q 0.6)** | **680,909** |
| best constituent: pack_only | 692,469 |
| forecast_only = round_robin | 804,322 |

| Condition of the rule | Met |
|---|---|
| lower total than the best constituent | yes (1.7% lower) |
| no more wrong plans | yes (0 and 0) |
| sign test | **no**: 28 wins, 22 losses, 10 ties, p = 0.24 |
| latency | yes |

What it means, with the comparisons the rule does not use:

- Composition is not shown to beat exact packing alone on this family.
- Two simpler methods had lower totals: LPT on GREG's forecasts (25-18 against routed, 17 ties) and LPT on a 20-run median (25-25, 10 ties). Exact packing on a forecast buys nothing over the greedy rule here.
- The router and the compiler chose the static recipe on every item, so routing added nothing.
- The two runner counts of one run share its durations, so the 60 items are not 60 independent observations. That makes the test's p-value too small, if anything; the verdict does not change.
- Three natural families lift, as before; that is now three of five, not three of four. F9 is not redesigned or retested.

## How the run went

The first attempts on 2026-12-18 and 2026-12-23 stopped before scoring: the runner refuses a window with unfinished CI runs, and one attempt was killed by a time limit while it was still downloading. No outcome was printed or stored until the one completed run. The items are fixed by the freeze (the first 30 usable runs), so waiting could not choose them. A CI job re-run by GitHub in the meantime contributes its latest attempt, as declared.

- `results-v7.json`: every item, plan and summary.
- `index-record-v7.json`: added after the run. The report lacks a finish time and a source commit, so this record supplies them, says where each came from, and restates the verdict for the evidence index. A test checks its figures against `results-v7.json`, which is unchanged.
- `cortex/evaluation/data/ci_jobs_heldout.json.gz`: sha256 `36819891bdda2906ee519cdf0de6cd7b5c3abdd00b44f50394f132c85f487d4d`.
- `cortex/evaluation/data/ci_jobs_bridge.json.gz`: sha256 `1a2a2655c70751fb83dff65e5075eed6496c06c0576b6e4b1494d2ab486a3d33` (runs between the development window and the freeze; history only, never items).

**Spent data.** Canonical CI runs created from 2026-12-15T03:33:58Z to 2026-12-23T13:09:00Z are no longer unseen for any later evaluation. The exposure ledger names this freeze under the files it cannot parse (they declare a time window, not seeds), so this line is the record.
