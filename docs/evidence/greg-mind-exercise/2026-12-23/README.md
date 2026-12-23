# The Mind exercised on GREG's own CI bottleneck, 2026-12-23

`trace.json` records three missions run through the canonical `Body`. They asked one real question: how can GREG
relieve its Canonical CI bottleneck? The coverage record built from it is
[`MIND-COVERAGE-2026-12-23.md`](../../../collaboration/MIND-COVERAGE-2026-12-23.md): 49 of the 66 items that stood at
INTEGRATED are now EXERCISED, and 17 are not.

## What this is not

- Signed with a **test founder key, not Alfonso's**, on a temporary body in a container. No founder use. VEPMC 0.
- **Not a benchmark and not evidence of benefit.** EXERCISED means the mechanism ran inside a mission and left a
  receipt. No baseline ran, so there is no VPL claim.
- Nothing was changed. Every action was read-only, cost $0 and targeted `cognition:*`. Nobody has acted on an answer.
- The body's ledger was deleted after the run. The trace keeps each receipt in full with its ledger sequence and hash,
  but the ledger chain itself can no longer be replayed.

## What ran

| Mission | Capability | Result |
|---|---|---|
| `m:ci-relief` (12 questions) | `cognition.solve` | ACHIEVED, appraised VERIFIED |
| `m:ci-relief-first-pass` (one question, two priors) | `cognition.compose` | CONFLICT kept, both views retained; VERIFIED |
| `m:ci-relief-policy` (may mutation gates stop blocking?) | `cognition.solve` | routed to a human; the test key signed "reject"; VERIFIED |

The test key attached seven withheld methods (`test_key_attached` in the last step) and the SciPy assignment solver that
Capability Genesis found and qualified when no attached method could answer. These attachments ended with the body: no
capability is founder-attached.

## Inputs

- **Measured:** `ci-dev-summary.json`, a per-job summary of 428 runs from 2026-11-05 to 2026-12-14. It comes from the
  first-party *development* extract; its sha256 and window are in the file. No held-out data was opened.
- **Read from this checkout:** test-file line counts, workflow timeouts and the `greg.cognition` import graph.
- **SYNTHETIC or ASSUMED:** payoffs, the runner price, urgencies, link strengths, the 3-minute split overhead and the
  equal split. Each is labelled in the request that uses it.

## What the answers say, on those inputs

- Splitting job 1 alone cuts the mean run from 111.5 to 103.1 minutes, because job 10b (95.9 minutes at the median) is
  nearly as long as job 1 (99.7). Splitting jobs 1, 10 and 10b gives 82.8.
- Splitting job 1's suite by the five test areas used here does not balance over three runners: `greg-other` alone is 61
  of about 143 thousand lines.
- The release check starts on a tag that is already public, so on its own it cannot stop an uncleared release. This
  comes from the workflow's trigger, encoded by hand; nobody tested it.

## How an item counts

`exercised()` in `scripts/greg_mind_exercise_trace.py` derives the list from the retained receipts:

- An operator that **computes** (17) counts when its analysis is on the receipt and the number, recomputed by a route
  that does not call the compiler, agrees. All 17 agree, and so do the four solver answers recomputed the same way.
- An operator that **adds a requirement or dissent** (7) counts when its text is on the receipt. Nobody has yet
  met those requirements.
- An operator that **changes the candidate set** (6) counts only when the method it prefers was selected because of it.
- `first_principles` and `steelmanning` compute no number; their typed slots are on the receipt.
  `sensitivity_analysis` counts by its recorded re-runs.

`anti_ruin` counts for its tail-bound requirement only; the composition it prefers was not a candidate.
Two items do not count although their route ran: `L3.human_adjudication` (a test key signed the answer; no person judged)
and `L5.new_intelligence` (Genesis acquired an installed algorithm and invented nothing).

The 17 items that did not move are listed with reasons in the coverage record.

## Limits of GREG found by the run, and repaired with it

Each has a test that failed before (`tests/unit/test_greg_compiler_silent_limits.py`).

1. A `claim` on a high-consequence request could never be answered: the compiler dropped the caller's
   `formalization_complete` when it inverted the claim. It now returns a conditional verdict (`WORLD_UNVERIFIED`).
   `release-check` was written before the repair and still encodes its negation by hand.
2. On a composition route, `sensitivity_analysis` was listed as applied but nothing was re-run. The receipt now says so
   in its dissent.
3. `backcasting` gave a task with no declared duration a length of 1 without saying so, and the first recomputation
   disagreed for this reason (4 against 5). The analysis now names those tasks; this request declares every duration.

## Check or repeat it

    python scripts/greg_mind_exercise_trace.py --check
    python scripts/greg_mind_exercise_trace.py --out DIR

`source_commit` in the trace is the parent commit; the script was committed after the run. A new run reads the checkout as it is then, so its numbers move with the test suite.
