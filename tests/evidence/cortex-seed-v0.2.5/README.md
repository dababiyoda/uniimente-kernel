# Cortex 0.2.5: the freeze hashes everything a scored run loads

The 0.2.4 freeze missed four modules the policy engine now imports (`policy/disclosure.py`, `provenance/__init__.py`,
`provenance/digests.py`, `provenance/ledger.py`). They are in `FROZEN_CODE` now. `egregore/interventions.py` also
changed once more: the host of a capability declares what it causes. 0.2.3 and 0.2.4 are kept unchanged.

- `cortex/evaluation/freeze-v0.2.5.json` and `cortex/evaluation/seed_genome/freeze-v15-pr540.json`: new manifests. No Cortex
  method, routing rule, gate, suite or scoring rule changed.
- `heldout-results.json`: a regression check on items already observed, not a fresh claim. 84 of 84 rows equal
  0.2.4 in everything but latency and the receipt id, which binds the version. The two model baselines were not run
  (no local model), as before.
- `scripts/ci/replay_seed_compatibility.py`: 120 of 120.

No new capability, admission, attachment or authority.

Rollback: revert the commit.
