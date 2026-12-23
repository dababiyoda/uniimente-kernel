# E.G5: both organs' own records reconcile with the Gate receipts

- `fail-before-aa33db18.log`: `tests/unit/test_greg_organ_correlation.py` on #438's head, 15 of 15 fail.
- `real-organs-pass-after.log`: `test_greg_organ_observer.py` and `test_greg_organ_correlation.py` with the real DALEOBANKS at #107 (29d9eec) and WealthMachine at #51 (f21e3f1), RailScout #9 at 232f724: 24 passed (SANDBOX, per-test keys).
- `mutants.log`: `scripts/ci/check_organ_verdict_mutants.py` with real organs. The five new observer mutants are caught. The live-exchange mutant is invalid here because DALEOBANKS main pins kernel boundaries 4999acff, so the live exchange refuses it until DALEOBANKS #96's pin upgrade lands (pre-existing, not caused by this change).

Stale-record correction: `../organ-observer-2026-12-15/DALEOBANKS-publish-attempt-correlation.patch` no longer applies to DALEOBANKS main after #98-#103. DALEOBANKS #107 supersedes it.
