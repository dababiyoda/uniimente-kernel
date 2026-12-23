# loader

Governed module lifecycle (FBO §4.4). A manifest is data; the loader records
what is installed, attached and active, and runs no module code.

- `activate`, any widening in `amend`/`replace`, and a `rollback` that widens
  need a named human. The name is attributable, not authenticated
  (`docs/deliberations/GAP-FOUNDER-AUTHENTICATION-2026-08-24.md`).
- `ModuleLoader.resume(ledger)` rebuilds state after a restart. ACTIVE comes
  back PAUSED. Module data and callables do not come back: use `export_state`
  before stopping and `bind` after.
- `InstitutionalRuntime.boot` resumes one as `runtime.modules`.
- Not mandatory: `capabilities/instantiate.py` consults a loader only when given
  one. Whether it must is a founder decision.

Tests: `tests/unit/test_module_loader.py`.
