# CANARY-0001 — GO / NO-GO decision packet for Alfonso

**Status:** AWAITING FOUNDER DECISION. Nothing in this document executes the canary.
Ruling 8 ("Do not execute that real canary yet") remains in force until Alfonso
rules otherwise through a channel he chooses. This document is not that channel.

## The canary (from `graduation/packet.py`, sealed)

Publish one narrowly bounded item to a DALEOBANKS-owned channel, observe it from
outside the institution, and reconcile the observation against the receipt.

- Consequence class `external_contact`; budget $0.00; exposure ceiling $0.00.
- Identity `spiffe://uniimente.internal/organ/daleobanks/bridge`.
- Preregistered prediction: success probability **0.55**.
- Success = Gate `committed` + receipt; item retrievable by an outside observer;
  retrieved digest equals witness `payload_hash`; OutcomeRecord `externally_verified`
  by an observer distinct from the actor; `clean_verified_outcomes == 1`.
- Kill on: any effect outside the single target; any spend; item not deletable;
  any second publication; acting identity differs from declared identity.
- Rollback: delete the item. Incomplete by nature (caches, readers).

## What is ready (internal evidence only)

| Item | Evidence |
|---|---|
| End-to-end rehearsal through the real Gate, real witness v2, receipt, reconciliation | `tests/integration/test_graduation_rehearsal.py` |
| Witness records containment confidence (1.0, 10/10 predicates) and prediction (0.55) separately | CONTRADICTION-0003 §8; rehearsal tests |
| Rehearsal cannot move CVO | same test file, final assertion |
| Bridge D refuses self-attestation; only `EXTERNALLY_VERIFIED` outcomes from a different actor calibrate | `test_bridge_reality_to_learning` |
| Isolated identity for the DALEOBANKS bridge workload | `4ecbff10`, hostile tests |

## What is not ready, and only Alfonso can supply

1. **The GO itself** — authorization for one external consequence (withheld by ruling 8).
2. **A live DALEOBANKS platform credential** for the one channel.
3. **A public network surface** for that one call (the #31 transport half is absent by design).
4. **Ratification of CONTRADICTION-0003 reading B**: for a preregistered canary, the
   evidence floor (0.7 for this class) reads *containment confidence* (1.0), while the
   honest success prediction (0.55) is recorded beside it for calibration only.
   Without reading B the floor refuses the canary, which is a correct refusal, not a bug.
5. **Workload key custody**: who generates and holds the DALEOBANKS bridge private key.

## Decisions requested

| Decision | Options |
|---|---|
| D1 Reading B | RATIFY · REJECT (keep floor on prediction; canary stays refused) · AMEND |
| D2 CANARY-0001 | GO (with D1 ratified and items 2, 3, 5 supplied) · NO-GO · DEFER with a review date |
| D3 Key custody | founder-held hardware key · platform secret store · other |

## Assessment (a recommendation, not authority)

Internally the path is as ready as internal evidence can make it. Every remaining
blocker is one no build session can supply. If Alfonso wants CVO to move from 0, the
cheapest decisive step is: ratify or reject D1, then GO or NO-GO on D2. A NO-GO or
DEFER is fully compatible with current work: Alpha and every internal goal continue
without it, and CVO = 0 stays true.

The one-sentence risk: the item is public and can't be fully unpublished. That is why
its content has to be harmless if it stays up.
