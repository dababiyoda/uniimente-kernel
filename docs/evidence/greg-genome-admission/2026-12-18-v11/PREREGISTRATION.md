# Genome admission v11: pre-registration (2026-12-18)

**Status:** pre-registered. This file is committed before `freeze.json`, and both are committed before any held-out
instance is generated. The run refuses to report if any frozen input differs.

v11 closes the remaining gaps in the Mind coverage record (`docs/collaboration/MIND-COVERAGE-2026-12-15.md`, PR #373),
at the founder's instruction of 2026-12-15: "Build the remaining coverage gaps, all of them". Five lanes built from the
integration head `6cc647ac` (branches `claude/v11-lane-A` to `-E`, kept unchanged as lineage). The lead merged them on
`claude/v11-gap-wave`, which branches from the integration head `dabf614e`; that head already contains #439, whose
`admission.py` change is therefore inside this freeze. All development used seeds 0-9 only.

Lanes D and E are not admissions. Lane D gives the Competency Compiler an executable analysis for each of the 19
directive mental models that had none. Lane E connects six Layer 5 items (antifragility, community, buildability,
distinct metrics, reality ledger, victim protection) to the consumers that use them. Both are verified by tests and
mutation gates (21/21 and 20/20), not by this run.

## What is fixed before the run

| Item | Value |
|---|---|
| Run id | `2026-12-18-v11` |
| Held-out seeds | 2100-2129 (`--heldout-start 2100`) |
| Families | the eight below: four new at 1.0.0, four re-versioned to 1.1.0 |
| Rule | `RULE` verbatim, unchanged since v2; `decide()`, `COST_RATIO` 1.25 and `ALPHA` 0.05 unchanged |
| Smoke | one canonical-path smoke per family on its first held-out seed; a failure blocks DEFAULT |
| Code | the harness's import closure and all of `greg/cognition`, at the commit that adds `freeze.json`, hashed in it |
| Run | once, in a clean detached worktree at the freeze commit. A crash is recorded, never retried |
| Machine | starts only when the 1-minute load is below 1.5; start and end load recorded |

**Why 2100-2129 are fresh:** the harness's spent-seed check finds no admission run in 2000-2199. The range is not
P8-reserved and not a development range. The harness's spent-seed and reused-instance checks run again at freeze time.
(2000-2029 was rejected beforehand: an earlier record touches 2001.)

## Families (8)

| Family | Layer | Coverage item | Baseline | Competitor | Dev result (seeds 0-9, not part of the rule) |
|---|---|---|---|---|---|
| `formal_type_infer` 1.0.0 | 3 | L3 type-level guarantees | monomorphic inference (let-generalisation off) | the same unification engine reporting where unification failed, as an ML compiler does | vs baseline 6-0-4 (p .016); vs competitor 2-0-8 (p .25); would be NICHE |
| `develop_membranes` 1.0.0 | 4 | L4 bounded membranes | isolated compartments | unbounded sharing with a two-way circuit breaker | vs baseline 10-0-0; vs competitor 7-0-3 (p .008); would be DEFAULT |
| `collective_ecology_dynamics` 1.0.0 | 2 | L2 ecological dynamics | fixed per-niche portfolio | sliding-window UCB, one bandit per niche | vs baseline 8-2-0 (p .055); vs competitor 8-2-0 (p .055); would be EXPERIMENTAL |
| `forecast_robust_median` 1.0.0 | 3 | robust forecasting | naive Gaussian | `forecast_quantile` (the admitted forecaster) | vs baseline 9-1-0 (p .011); vs competitor 7-3-0 (p .17); would be DEFAULT |
| `control_robust_tube` 1.1.0 | 3 | was EXPERIMENTAL (v8) | nominal MPC | open-loop min-max MPC | vs baseline 9-0-1 (p .002); vs competitor 7-0-3 (p .008); would be DEFAULT |
| `evo_ga_factored` 1.1.0 | 3 | was EXPERIMENTAL (v7) | hill climbing | CP-SAT | vs baseline 8-1-1 (p .020); vs competitor 4-6-0; would be DEFAULT |
| `forecast_judgment_pool` 1.1.0 | 3 | was EXPERIMENTAL (v8) | simple mean | median | vs baseline 4-0-6 (p .0625); vs competitor 8-2-0; would be EXPERIMENTAL |
| `search_mcts` 1.1.0 | 3 | was EXPERIMENTAL (v7) | flat Monte Carlo | alpha-beta | vs baseline 3-2-5 (p .5); vs competitor 5-2-3; would be EXPERIMENTAL |

Every benchmark is synthetic (mathematical or declared simulated worlds; see `greg/cognition/worlds.py`). No verdict
here says anything about a natural workload.

## Disclosures (part of this pre-registration)

**Changes made after a development result was seen:**
- **`develop_membranes`:** the permeability grid was widened after the first dev run (the safe cap was 1-2% of demand,
  so the grid never reached the shortfall). The world, arms and score did not change.
- **`develop_membranes`, finding:** the candidate chose inflow-only closure on every dev seed and unbounded
  permeability on 8 of 10. A binding bound helped on at most one seed, by 1e-4. A one-way breaker (an ablation, not
  an arm of the rule) equals the candidate on 9 of 10 seeds. **A DEFAULT verdict here would show that one-way
  selective closure helps; it would not support the hypothesis that bounded permeability helps.**
- **`formal_type_infer`:** after the dev runs the request and answer moved to a flat wire format, because the cognition
  path refuses nesting deeper than 16. Language, arms, generated terms and score are unchanged; the dev re-run gave the
  same outcome on every seed. **The competitor shares the candidate's engine** (no independent let-polymorphic
  implementation is installed), so the comparison isolates the certificate and minimal blame, not the inference.
- **`collective_ecology_dynamics`:** the competitor was chosen by a rule declared before any dev run (the strongest of
  discounted UCB 0.675, sliding-window UCB 0.829 and discounted Thompson 0.805). After the dev run, a library mutation
  test found the verifier accepted a changed choice that scored the same; a replay check was added and the dev result
  was unchanged. Ablations on dev: only crowding helps; removing extinction, shrinkage, migration, forgetting or
  immigration leaves quality equal or higher.
- **`forecast_robust_median`:** after the first dev run a unit test showed the shift detector one index early; the fix
  is in solver and verifier. Before: 9-1 and 7-3, mean -0.4047; after: same counts, mean -0.3966. A verifier
  divide-by-zero was also fixed (a crash, not a result). F9's CI data is never read (AST-tested).
- **The four 1.1.0 versions:** each diagnosis, mechanism change and predicted effect was written before the change was
  implemented and committed before any dev run (`notes["version_1_1_0_declaration"]`). No design was changed after a
  dev result.
  - `control_robust_tube`: affine disturbance feedback replaces the fixed-gain tube; the output gains an optional
    `disturbance_feedback` field and the certificate's cost fields changed.
  - `evo_ga_factored`: a memetic GA (each child improved by the baseline's own hill climbing). **On dev it wins more
    seeds than 1.0.0 but has lower mean quality.**
  - `forecast_judgment_pool`: leave-one-out choice between the 1.0.0 log-odds pool and the plain mean.
  - `search_mcts`: **the solver is unchanged; only the benchmark world changed** (positions with exactly one winning
    move), because the old world was at the ceiling for every method. A verdict on 1.1.0 is a verdict on this world.

**What stays as it was:** the frozen v7 and v8 verdicts on the 1.0.0 versions remain negative evidence and are not
rewritten. Evidence lookups bound to a version read 1.1.0 as not admitted until this run reports.

## What the outcome changes, and what it cannot

- **DEFAULT or NICHE** makes a genome routable at its version. It attaches nothing; attaching is the founder's decision.
- **SUPERSEDED, EXPERIMENTAL or REJECTED** excludes a genome from routing and is reported as prominently.
- **No retry and no redesign under this run id.** A losing candidate is not changed and re-run here.
- **Synthetic only.**
