# Package 3 — Amendment 003: SR-003 subject binding (gate emits witness v2)

**Authority:** FOUNDER-RULING-2026-08-22, ruling 3 (one coordinated
versioned signed-contract migration), executed in the founder's later
execution order: *CONTRADICTION-0002 → CONTRADICTION-0003 → Witness v2 live
emission → …*. Internal, reversible, consequence-inert; on the branch
`claude/opus-maximus-audit-eay0ek` only. Not merged.

## Why the sealed tests moved

`policy/consequence_gate.py` changed (commit `9504faf3…`) so that it writes a
signed witness contract v2 record. The gate is one of the twelve continuity
artifacts, so the current subject binding `SR002` stopped matching the
worktree — correctly. A new reviewed binding, `SR003`
(`evolution/repair/subjects.py`), names that commit and its bytes.
`test_each_binding_is_true_of_the_commit_it_names` proves both SR-002 and
SR-003 hashes against `git show <commit>:<path>`, not against the worktree.

## Files moved (exactly these; `AMENDED_BY_003`)

- `tests/unit/test_repair_adapters.py` — live continuity compared against SR003.
- `tests/unit/test_repair_harness.py` — experiment run against SR003; `sr003` compatibility record and CLI subject.

## What did not move

`evolution/repair/spec.py`, `SPEC_SHA256`, `EXPECTATIONS_SHA256`, every frozen
threshold, edge triple, refusal count and prediction. SR-001 and SR-002
bindings are unchanged and remain true of their own commits.
