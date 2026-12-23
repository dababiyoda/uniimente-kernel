# Cortex 0.2.4: what the formal engines may conclude

Source: founder directive of 2026-12-23, section 6 (board claim 8003633631).

## What was wrong, each reproduced on `321f3aac`

| Input | 0.2.3 answered | 0.2.4 |
|---|---|---|
| Does `x = 7` follow from `x > 5` and `x < 3`? | Yes, from both engines, so the second "confirmed" the first | `CONTESTED`: the constraints contradict each other, with the conflicting ones named |
| `3x = 1` | `x = 0.3333333333333333`, "formally exact" | The same number, marked as rounded, with `1/3` beside it |
| A whole number's example value `2.5` | Read as 2, and agreed | Refused |
| A true/false example value `"false"` | Read as true, and agreed | Refused |
| A range such as `[5, 3]` | "Infeasible", with no constraint to blame | Refused, naming the variable |
| A whole number in `[0.5, 4.5]`, CP-SAT | Range cut to `[0, 4]` | `[1, 4]` |
| `x = 10**400`; a range of `10**20` in CP-SAT | The engine crashed | An exact answer; "outside this engine's range" |

Where the consistency question cannot be asked in the budget, the guarantee stands and says so.

The resolution prover (`prove_resolution`) has the first problem too: a valid proof from contradictory premises proves
any goal. Its verdict is unchanged, because the proof is valid. The verifier now says that it is empty.

## Evidence

- `tests/unit/test_solver_conclusions.py`: 29 tests.
- `scripts/ci/check_solver_conclusions_mutants.py`: 15 of 15 faults caught.
- `cortex/evaluation/freeze-v0.2.4.json` and `cortex/evaluation/seed_genome/freeze-v16.json`: new manifests beside the
  old ones (v16 replaces this change's first seal, kept as `freeze-v15-pr564.json`: v15 went to #521). The seed's only changed inputs are `cortex/contracts.py` (the version) and its own runner.
- `heldout-results.json`: the 42 held-out items were **already seen** under 0.2.1 to 0.2.3. This is a regression check,
  not a fresh claim. Every score, state and outcome equals the 0.2.3 record.

## Not claimed

No new capability, admission, authority or spend. Whether an encoding says what the person meant is still not proven.

## Rollback

Revert the commit. The 0.2.3 manifest and evidence remain valid for the 0.2.3 code.
