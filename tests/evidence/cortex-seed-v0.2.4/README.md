# Cortex 0.2.4: re-frozen because the policy engine it imports now requires a consequence disclosure

The Cortex freeze hashes every repository module the scored path imports. Two of them changed with informed
authorization (founder directive of 2026-12-23): `policy/engine.py` and `egregore/interventions.py`. The 0.2.3 freeze
is kept unchanged and stays valid for the 0.2.3 code; a new version has its own.

- `cortex/evaluation/freeze-v0.2.4.json` and `cortex/evaluation/seed_genome/freeze-v14-pr540.json`: new manifests. No Cortex
  method, routing rule, gate, suite or scoring rule changed.
- `heldout-results.json`: the 42 held-out items were already observed under earlier versions, so this is a regression
  check and not a fresh claim. All 84 rows (two arms) have the same disposition, state and score as 0.2.3. Routed mean
  quality 0.964, 0 critical errors. The two model baselines were not run (no local model), as before.
- `scripts/ci/replay_seed_compatibility.py`: 120 of 120.

No new capability, admission, attachment or authority.

Rollback: revert the commit.

Correction, same day: this freeze was incomplete. The policy engine now imports four modules it did not hash
(`policy/disclosure.py`, `provenance/__init__.py`, `provenance/digests.py`, `provenance/ledger.py`), and the results
file here says so itself under `unfrozen_code_loaded`. The full suite caught it. 0.2.5 hashes them; use 0.2.5.
