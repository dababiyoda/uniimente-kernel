# Cross-organ decision reversal, 2026-12-15

**Product delta.** A standing pilot-decision mission, given its dependents and the organ checkouts (`templates.pilot_decision(..., organs=...)`), now carries every revision of its decision to the organs whose state rests on it. Each organ applies the revision through its own code to its own durable inbox and returns a signed acknowledgment. The Kernel verifies that acknowledgment and records it on the canonical ledger. Before this change, the consequences file named each dependent and the disposition it had to take, but no organ ever read it.

| Organ | What a CONDITIONAL to WALK_AWAY reversal does | Code |
| --- | --- | --- |
| WealthMachine | Revises the recommendation. Invalidates the assumptions derived from the superseded decision: expected fee revenue drops from 50000 cents to 0. Cancels or suspends venture-cell outreach and delivery preparation. `may_proceed` withholds a step when its basis is superseded or unknown. | `src/services/decision_supersession.py` |
| DALEOBANKS | Withdraws each draft written from the superseded decision. Keeps the corrected text as a new draft held for the founder. The publication seam refuses a withdrawn draft before any grant is used, and withholds every publication when a configured inbox cannot be read. | `services/decision_supersession.py`, `services/publish_authority.py` |
| PumpStation | Withdraws unexecuted funding proposals. A proposal already committed or collected is marked `reconcile_required` and is never erased. The simulated allocation is the fold of these dispositions; committed cents stay 0. | `server/src/kernel/supersession.ts` |
| Kernel | One contract and one acknowledgment contract. A Python inbox (dedupe by supersession id, monotonic revisions, conflict refusal). `consequence.propagate` and `consequence.status`. Redelivery after an interruption under a founder-signed mandate (`standing_reconciliation.idempotent_delivery`). | `adapters/supersession_inbox.py`, `contracts/decision-supersession.schema.json`, `contracts/supersession-ack.schema.json`, `greg/propagation.py` |

No new bus, treasury, authority system or second Kernel. The transport is the pinned bridge transport v2 with per-invocation, identity-scoped keys. Every message states `authority_created: false` and `financial_authority: false`, and every inbox refuses a message that claims otherwise.

## Tests (container, synthetic fixture, test key)

- **Kernel, `tests/unit/test_greg_propagation.py`: 6 passed.** The end-to-end tests run all three real organs from their committed HEADs, network-denied, and cover:
  - the reversal applied once by each organ;
  - an interruption in the middle of propagation (one organ had applied the message, but its acknowledgment was not yet recorded), settled as `RECONCILED_REDELIVERABLE` with no founder question; that organ answered `duplicate` and nothing was applied twice;
  - an organ the mission does not configure, which is reported as `not_configured` while the others converge and an unrelated mission keeps running.
- **Mutants:** three in propagation and three in the attestation ladder. Each fails a test.
- **Organs:** DALEOBANKS 392/392 (5 new). WealthMachine: 3 new tests pass; the 6 failures that remain fail identically on the parent commit (packaged-startup and installed-composition tests that depend on the environment). PumpStation: 4 new tests pass; its 13 existing failures are unchanged on the parent commit (a missing pinned Kernel lock file).
- **Cross-language:** a Python-signed message verifies in TypeScript, and the TypeScript acknowledgment verifies in Python. Digests match byte for byte, including non-ASCII text.

## Defect found and fixed

An affected organ that a mission did not configure left the propagation check failing forever. The mission blocked, and when evidence changed it never re-decided for any organ. Convergence is now judged over the organs the mission can reach; the others are reported and their own gates withhold.

## Limits

- The organ stages run network-denied but are not Landlock-confined yet.
- HMAC means each verifier could forge. This is recorded in every acknowledgment row as `key_holders`.
- External verification: none. VEPMC remains 0.
