# The pilot decision transfers to four new kinds of business record, 2026-12-23

**Product delta.** GREG's pilot decision was written for freight exceptions. It now decides from a buyer's own export of invoices, supplier credits, payments or maintenance work orders, on the same mission path, with the same supersession and appraisal. It also gained two behaviours all domains share:

- **It abstains** when the evidence states no value for the cases the decision turns on.
- **It treats an export as a lead.** PROPOSE needs the buyer to confirm cases worth more than the fee. The decision names the fewest that would settle it.

## Held-out result

Declared in `scripts/greg_pilot_transfer_eval.py` and committed at `f5344699` before the held-out seeds (9000-9039 per domain) were run, once. Development used seeds 1-20. Synthetic buyers with planted truth.

| Domain | Correct of 40 | Without transfer (baseline) | Believing the export (ablation) | Proposals where a party loses: rule / baseline / ablation | Good pilots missed |
| --- | --- | --- | --- | --- | --- |
| Invoice discrepancies | 39 | 30 | 37 | 0 / 10 / 3 | 1 |
| Supplier credits | 38 | 32 | 34 | 0 / 8 / 6 | 2 |
| Duplicate payments (procurement) | 37 | 33 | **38** | 0 / 7 / 0 | 3 |
| Maintenance documents | 40 (18 of them ABSTAIN) | 20 | 40 | 0 / 10 / 0 | 0 |

All four meet the declared bar (at least 85% correct, at most 5% false proposals, better than the baseline). The confirmation step removed all nine false proposals; it cost one good pilot in duplicate payments, where a clerk's wrong answer refuted a real case.

| Measure | Result |
| --- | --- |
| Domain-specific code | 3 to 10 lines per domain; the shared rule is reused whole |
| Human expertise | what makes a row an exception in that domain, once; no expert was consulted |
| Time to a decision | under 1 ms of computation; the buyer's confirmations are the real delay and were not timed |
| Evidence cost | one export, the buyer's resolved list, and a median of 1.5 to 3 confirmed cases, for 48 of 160 buyers |
| False positives and misses (cases) | 162 flagged cases were not real, in invoices and credits; 34 real ones were missed, 30 of them duplicate invoices typed differently |
| Buyer value if every proposal were accepted (synthetic) | rule $31,193; baseline $20,946 with 35 losing deals among 76 |
| Our contribution (synthetic) | rule $14,918 on 35 deals; the baseline's $45,464 comes with those 35 losing deals |
| Reused competence | duplicate handling, incumbent reconciliation, both-parties-gain rule, supersession, appraisal |

## Tests

`tests/unit/test_greg_pilots.py`: an invoice export on a real Body goes CONDITIONAL, CONDITIONAL, PROPOSE as the buyer answers, each decision appraised VERIFIED; abstention; malformed and contradicting input refused. Freight and warranty decisions are unchanged.

## Limits

- The buyers and their errors were invented here, by the author of the rule. This shows the mechanism transfers, not that a real export looks like these.
- One clerk error rate (3%) was tried. A buyer who confirms falsely in its own favour is not modelled.
- Legal entitlement to a credit or refund is not judged.
- Verified buyer value and cash collected: $0. **VEPMC:** 0. **Authority delta:** none; a proposal is a private recommendation.
