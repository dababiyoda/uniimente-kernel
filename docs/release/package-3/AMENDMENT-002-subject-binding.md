# Package 3 — Amendment 002: subject binding (record of SR-001 / SR-002)

**Status:** recorded, not authored here.
**Authority:** SR-001 founder directive (2026-09-08, `docs/FOUNDER_INTENT_LEDGER.md`,
"SR-001 bounded recovery"), implemented on `main` in `b2f101a9` and continued in
`d7c235ae` / `b6bb71fa`. This branch did not decide it. It merged `main` on
2026-12-15 and found three sealed repair files had moved; this record declares
the move so the content-pin guard (`tests/unit/test_repair_frozen_corpus.py`)
can tell a declared amendment from a smuggled one.
**Resolves:** `docs/deliberations/CONTRADICTION-0002-continuity-baseline.md`.

## What changed on main

`evolution/repair/subjects.py` introduced explicit `SubjectBinding`s:

| Subject | Source commit | Meaning |
|---|---|---|
| `package3-original` (`FROZEN`) | `spec.BASELINE_COMMIT` | the sealed experiment's original continuity baseline |
| `sr001-boundary-0.1.1` (`SR001`) | `3e059c20…` | the gate after SR-001's authorized repair; historical |
| `sr002-0.1.0` (`SR002`) | `07af5758…` | the current reviewed source binding for new evaluations |

The historical continuity check no longer reads the live worktree. It reads the
twelve artifacts from git at the recorded commit (`git show <commit>:<path>`),
which is the "freeze copies" remedy of CONTRADICTION-0002 Option A with the git
object store as the frozen copy. Live evaluations name a separate, reviewed
subject (`SR002`). Neither rewrites the sealed experiment.

## Files moved (exactly these; `AMENDED_BY_002`)

- `tests/unit/test_repair_spec_frozen.py` — historical continuity now read from git at `spec.BASELINE_COMMIT` (and SR-001 at its own commit).
- `tests/unit/test_repair_adapters.py` — continuity compared against the distinct `SR002` subject binding.
- `tests/unit/test_repair_harness.py` — experiment run against the `SR002` subject; compatibility subject recorded.

## What did not move

- `evolution/repair/spec.py` — byte-identical to its Amendment 001 pin
  (`349c7346…`). `SPEC_SHA256` and `EXPECTATIONS_SHA256` are unchanged; the
  Amendment 001 proof that no expectation value moved still holds.
- `tests/unit/test_repair_candidates.py`, `tests/unit/test_repair_inertness.py`.

## Residual duty (not dropped)

The live gate is still pinned — now by the *current* subject binding rather
than by the sealed spec. Changing `policy/consequence_gate.py` (e.g. to emit
witness v2) therefore requires a new reviewed subject binding, not an edit to
the sealed experiment. That is the correct separation: *reproduce a historical
experiment* and *notice constitutional change* are now two mechanisms.
