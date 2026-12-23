# The Mind used on GREG's integration bottleneck, second run of 2026-12-23

`trace.json` records three missions run through the canonical `Body` by `scripts/greg_mind_gravity_trace.py`. The
coverage record built from it is
[`MIND-COVERAGE-2026-12-23-GRAVITY.md`](../../../collaboration/MIND-COVERAGE-2026-12-23-GRAVITY.md): 11 of the 17 items
no mission had used are now EXERCISED, and 6 are not.

## What this is not

- Signed with a **test founder key, not Alfonso's**, on a temporary body in a container. No founder use. VEPMC 0.
- **Not a benchmark and not evidence of benefit.** No baseline ran, so there is no VPL claim.
- Every action was read-only and cost $0. Nobody was contacted, and nobody has acted on an answer.
- The body's ledger was deleted after the run. The trace keeps each receipt in full with its ledger sequence and hash.

## What ran, and what it said

| Mission | Question | Answer |
|---|---|---|
| `m:integrate-faster` (standing goal, `gravity.turn`) | the strongest lawful next step to get tested work integrated sooner | keep integrating by hand: no other route was shown to beat it. Three inputs, if false, would change that |
| `m:compiled-quick-check` | which of nine test files should a 20-second check run? | seven files. Promised net value 77; the real run gave 81.09 |
| `m:data-rights` | may the uncleared third-party extracts stay public? | not GREG's to decide. It waits for a person, with the affected party's exposure ordering the options |

- **The queue result is evidence against an attractive idea.** Obsolete CI runs were being cancelled from 18:11 UTC, and
  the queue still grew from 456 runs at 15:05 to 524 at 23:11. The turn counts that as one trial without success. It
  does not show that cancelling failed: nobody measured what the queue would have been without it.
- **The quick check is a prediction made before its outcome.** The files had been timed once. GREG constructed the
  solver, promised a value, and only then were the chosen files run against the clock. An exhaustive search that
  shares no code with it finds the same 77. One second of waiting was priced at one test (ASSUMED).
- **The credit's basis changed, not its tally.** Before the run the method was credited on its own certificate; after
  it, on the observed outcome. The tally stays 1 of 1 because the two agree.

## Inputs

`integration-snapshot.json` holds each measured number with its time and source, and six verbatim excerpts from issue
96. Three numbers were read from GitHub by this session; the rest are other sessions' measurements, not repeated here.
Link strengths, effort hours and harm severities are ASSUMED. The contributors are agent sessions that share one
GitHub account, so counting each as a source overstates their independence.

## Limits

- The standing goal's turn was not separately appraised in this run: the appraiser reads bounded closures. A bounded
  mission with the same capability is appraised VERIFIED in `tests/unit/test_greg_gravity_turn.py`.
- That mission's check only asks that the turn executed nothing. It measures no progress on the goal.
- The red-team search tries one false input at a time. A pair that only works together is not searched.
- The rights severities are a session's guesses, and no misconduct is modelled, so lawful deterrence was not used.

## Still not used by any mission

A language model (none is configured), a person's judgment, forming an organ (draft #550), generating new intelligence,
learning from a real failure, and lawful deterrence. The coverage record gives each reason.
