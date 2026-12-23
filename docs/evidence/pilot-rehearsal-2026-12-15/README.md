# Pilot-decision rehearsal on a real body (2026-12-15)

A synthetic fixed-fee pilot is underwritten and decided on GREG's mission path, then put through worker loss,
a STOP between read and write, a restore from an older checkpoint, an unreadable operation record and a dependency
outage. Every case runs on a real `Body` with a per-test Ed25519 key (not the founder's), synthetic packets and no
network. Nothing is sent, billed or contacted.

## Replay

```
python -m pytest tests/unit/test_pilot_underwriting.py tests/unit/test_greg_pilots.py -v
```

`run.log` in this folder is that command's output at the commit that added this record.

## What each case shows

| Case | Test | Result |
| --- | --- | --- |
| Underwriting: a flag alone is CONDITIONAL; after the buyer's reconciliation (L01-L10 already resolved) the pilot is WALK_AWAY: buyer -$400, our contribution +$320, cash $0 | `test_pilot_underwriting.py` | 10 passed |
| Break-even at 9, 10 and 11 cases; value per case moved | `test_pilot_underwriting.py` | WALK_AWAY, WALK_AWAY, PROPOSE |
| Replayed reconciliation (same event id) and a new logo change nothing; conflicting replay refused | both files | no new decision |
| Standing mission: CONDITIONAL, then WALK_AWAY superseding it; earlier file never edited; each delivery VERIFIED | `test_a_standing_pilot_decision_walks_away_when_the_buyer_already_solved_it` | pass |
| A decision edited after delivery is REFUTED | `test_a_decision_edited_after_delivery_is_refuted` | pass |
| Worker dies mid-decision, before or after the write; every founder answer | `test_a_worker_replaced_mid_decision_never_decides_twice` (4 cases) | one question, no blind retry, at most one file |
| STOP after the read, before the write; disk lost; restore from an older checkpoint | `test_a_stop_after_the_read_writes_nothing_and_a_restore_from_an_older_checkpoint_decides_once` | nothing written after the STOP; restored body held until a signed resume; then one WALK_AWAY superseding the restored decision |
| Operation record unreadable after restart | `test_an_unreadable_operation_record_stays_in_reconciliation_and_nothing_runs_again` | UNCERTAIN, one RECONCILIATION ask, nothing re-run, mission not closed |
| Dependency outage while an unrelated engineering brief runs on the same body | `test_an_independent_brief_completes_while_the_pilot_dependency_is_down` | brief delivered and VERIFIED during the outage; pilot decides once after, no founder ask |
| Transfer to a warranty-claims case (30 claims, 9 flagged, 3 closed by the manufacturer's RMA system) | `test_the_pilot_path_transfers_unchanged_to_a_warranty_claims_case` | PROPOSE: buyer +$180, us +$180, cash $0; VERIFIED |
| Dependency that stays down | `test_a_pilot_dependency_that_stays_down_stops_being_retried_and_the_founder_is_asked` | 5 tries with back-off 60/120/240/480 s, then one NO_STRATEGY ask |

## Defects found by this rehearsal and fixed

1. **A STOP after the read let the write run** (`greg/missions.py`, `_step`). The tick checked for a STOP before each
   mission step, but a step observes and then dispatches; a STOP that arrived while the sensor read still let the
   decision be written in the same step. The step now checks again after observation. The STOP test fails without it.
2. **One dependency outage failed a strategy for good** (`greg/missions.py`, fold and `_record_outcome`). A
   capability refusing with `failure_class="transient"` (the host or a dependency was down; the capability did not
   act) was booked like any refusal, so the pilot never decided after its dependency came back and the founder was
   asked for a new strategy. It is now tried again after a growing back-off, at most `OUTAGE_LIMIT` (5) times in a
   row, then counts as failed as before. Every `transient` raise site in `greg/` was checked: each refuses before
   acting or is read-only computation.
   Superseded 2026-12-23: the integration line's rule replaced this one. GREG retries for as long as the outage
   lasts, with a delay capped at one hour, and does not ask the founder.

## Transfer measured

The warranty case ran through the same `pilot.status`/`pilot.decide` capabilities, `pilot-decision` template,
appraiser check and mission path with no change to any of them. The one change was in `greg/pilot_underwriting.py`
(50 lines added, 25 removed): a record lists `loads` or `cases`, and its reconciliation must name the same unit.
Freight output is unchanged, including the basis digest that names each decision file (checked against the previous
revision on the three freight packet sets of this suite). A reconciliation in another unit than its record is refused.

## Organ legs: everything prepared from a reversed decision follows it

`pilot.decide` takes an optional `dependents_dir`: the private artifacts prepared from earlier decisions, one JSON
file each, naming the decision file they came from. Each decision also delivers one consequences file, derived
only from the decision and the dependents, which the appraiser re-derives (`greg.pilots.consequences`).

| Leg | Under the CONDITIONAL → WALK_AWAY reversal | Under a current PROPOSE |
| --- | --- | --- |
| WealthMachine recommendation | `WALK_AWAY`, revised from `CONDITIONAL` (read from the superseded file, checked by the appraiser) | `PROPOSE`, not revised |
| DALEOBANKS draft | `corrected`; replacement text states the new verdict, buyer net −40000 cents, cash 0 | `stands` |
| Venture cell outreach step | `cancelled` | `held_for_founder` (GREG contacts no one) |
| Treasury commitment | `zeroed`; committed 0, collected 0, pending 0 | `pending_founder` 30000; committed 0, collected 0 |

The dependent files are read and never edited (the test compares their bytes). A consequences file edited to re-arm
the outreach step, or a receipt claiming a different prior verdict, fails re-derivation. Two mutants (outreach always
held; no revision read) each fail a test.

## Limits

- Container only, test key: no founder-tier metric moves; VEPMC stays 0.
- A delivery the founder confirms as executed without a Gate receipt stays REFUTED (gap H.G10, unchanged); whether to
  re-derive it from the delivered file is a founder decision.
- The organ legs run on GREG's side of the boundary: GREG derives what each dependent must become and delivers
  that record. The WealthMachine, DALEOBANKS and PumpStation repositories were not changed or run for this, and
  no organ reads the consequences file yet.
- The warranty figures are synthetic; no real manufacturer, claim or RMA system was used.
