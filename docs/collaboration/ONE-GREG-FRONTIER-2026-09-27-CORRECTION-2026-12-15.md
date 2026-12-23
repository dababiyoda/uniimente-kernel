# Correction to ONE-GREG-FRONTIER-2026-09-27 (dated 2026-12-15)

The September record (`ONE-GREG-FRONTIER-2026-09-27.md`) is kept unchanged as evidence of what was
true on 2026-09-27. This note corrects one statement in it and updates its status. Founder instruction,
2026-12-15 ("OPUS MAXIMUS ABSOLUTUM", section V): "Add a dated, narrowly scoped correction ... A reused
filename does not mean the earlier architecture has been adopted."

## 1. `greg/corrections.py` exists again, as a different mechanism

The September record says: "`greg/learning.py` (#119) and `greg/corrections.py` (#121) are absent". That
was true at `3edbcfe`. On the line at `6cc647ac` a file named `greg/corrections.py` exists. It is **not**
#121's engine.

| | #121 `greg/corrections.py` (`cb53196`, never on the line) | Line `greg/corrections.py` (first commit `56da7291`, 2026-11-05, S45-A) |
|---|---|---|
| Purpose | A founder correction of a mission strategy (`--correct avoid/prefer --scope ...`) re-ranks already-admitted strategies on later missions; `min_trials` of help retains it, harm regresses it, `binding` makes a founder RULE | A changed, expired, retracted or contradicted reading marks what rests on it (dependency-aware propagation of evidence corrections) |
| Contract | `correction.trial`, `correction.applied`, `critique.regression_closed` | Called once per Body tick, `greg/body.py`: `corrections.propagate(self.journal, now)` |
| Provenance | #121, stacked on #115; not merged; deferred to VEPMC = 1 by `GREG-RECONCILIATION-2026-09-30.md` | S45-A, on the line |
| Behaviour | Changes strategy selection | Changes no strategy selection; it invalidates dependents of a corrected reading |

Rule applied: functionality is identified by implementation, contract, provenance and behaviour, never by
filename.

## 2. Status of the September frontier

- The frontier role passed to `claude/greg-full-machine-completion-whgiee` (integration PR #196). #122's head
  `3edbcfe` is an ancestor of it. Being in #196 is not being merged to `main`.
- The absorbed routes #114, #118, #120, #122, #125, #126, #127 and #128 are retired. Each was verified
  2026-12-15 by ancestry and by re-running its surviving tests on `6cc647ac`. The nine section-53 items for
  each are in `KERNEL-PR-PLACEMENTS.json`. Branches are kept.
- #121's effect was reconsidered under the 2026-10-30 build-before-device correction and taken up as #96 claim
  7745043358 package B. It extends `greg/improvement.py`, not a second engine.

Authority delta: none. VEPMC: 0.
