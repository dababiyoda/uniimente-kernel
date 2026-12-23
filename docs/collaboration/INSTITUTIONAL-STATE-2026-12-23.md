# Where the institution stands, 2026-12-23

A dated snapshot of the line at `7342c18f` and 303 other open pull requests. Every ask and pull request is in
[`INSTITUTIONAL-STATE-2026-12-23.json`](INSTITUTIONAL-STATE-2026-12-23.json); the requirement map itself stays
`acceptance/directive-sections.json`. "Finished" below means that the pull request's own map says so. Nobody has
checked those claims together.

## Update, same day: the line took 79 of these pull requests

While this snapshot was being written, the integration owner merged a large wave. The line is now `321f3aac`, and
reports 13,468 tests passed and 0 failed on that tree. What changes below:

- **35 of the 56 finished asks are now in the line's code, but the map still reads 83.** One change may close at most
  five asks, so the owner is holding the rest for the founder's decision. For recorded progress, that decision is now
  the limit; the code itself is integrated.
- **The first batch below is overtaken.** Of its 24, only #445, #512, #484, #283, #292, #520 and #525 are not on the
  line.
- **The merge queue is now [issue #554](https://github.com/dababiyoda/uniimente-kernel/issues/554).** Use it for order
  and overlaps, not this file.
- **#445 was sent back for repair.** It conflicted with the new line, and an outside review found that a shared worker
  could send a typed credential past its browser gate. Both are fixed in the commit that adds this note.

The rest is kept as measured at `7342c18f`.

## The bottleneck is integration

| Measured | Value |
|---|---|
| Asks met on the line, 2026-11-05 to 2026-12-23 | 82 to **83** of 272 |
| Asks finished in open pull requests, not on the line | **56** |
| Pull requests opened / merged in the week of 2026-12-14 | 137 / 47 |
| Median time from opening to merge, for those that merged | 1.4 days |
| CI runs waiting / running at one moment today | 507 / 5 |
| Asks that only the founder can move | 32 |

Building is faster than integrating, so finished work piles up. CI capacity is the likeliest physical limit: a push
restarts every check, and hundreds wait. Founder authorization is not the main limit now: 56 finished asks need no
founder key, only a verified merge, which stays the integration owner's or the founder's decision. This does not
separate review time from CI time; nothing records when a review starts.

## Open pull requests

| State | Count | Meaning |
|---|---|---|
| Merges cleanly into the line | 89 | 15 of them untouched for over 14 days |
| Conflicts with the line | 25 | mostly the docs catalog, the intent ledger, `greg/appraisal.py`, `verifier/v2/criteria.json` |
| Stacked on another open pull request | 87 | 52 stale; largest stacks sit on #146 (16), #173 (14) and #11 (12) |
| Already contained in the line | 51 | can be closed after a check that nothing is lost |
| Targets `main` | 37 | 33 stale; median 81 days |
| Targets another branch | 14 | |

A clean merge means no text conflict. It says nothing about tests.

## Recommended first batch (overtaken, see the update)

These 24 merge one after another without a text conflict, in this order, and carry **42 of the 56** finished asks. The
result has not been tested; run the suite on the combined tree before any merge.

#445, #512, #484, #283, #292, #443, #481, #507, #446, #289, #425, #441, #450, #453, #456, #457, #462, #520, #525,
#416, #475, #479, #483, #282

The first three are one stack, so #445 gates two others.

Then resolve: #506 with #418 (both edit `greg/venture_books.py`), #521 and #501 (`greg/cli.py`), #461, #480, #478,
#528, #221, #419, #421, #527.

## Duplicate work found

| Subject | Where | Proposed owner |
|---|---|---|
| Trust floor, S44.A2 | #445 and #506, built the same day | #506; removed from #445 |
| S23.A3 and S39.A1 | #507 and #524 | the integration owner decides |
| S51.A2 | #480 and #283 | same |
| S5.A1 | #461 and #283 | same |
| S17.A1 | #289 and #292 | same |
| Signed review and critique checks, S30.A2 and S30.A3 | claimed by four sessions today | #445; the others withdrew or were told |

The S30 and S44 claims were made within minutes of each other, each after a search that found nothing. The search was
sound; the board has no way to reserve a unit. **Smallest fix:** read the board again after posting a claim, and yield
to the earlier one. If that keeps failing, a check can refuse a pull request whose ask another open one already closes;
the data is in the maps.

## All 272 asks

| State | Count | Next step |
|---|---|---|
| Met on the line | 83 | |
| Finished in an open pull request | 56 | integrate |
| Named in an open pull request, not finished | 40 | its owner |
| No open pull request names it | 28 | 15 of these wait on gaps recorded in `acceptance/missions.json`, mostly evidence tier |
| Standing rule | 13 | guarded, never "finished" |
| Waits on you or the outside world, as recorded | 52 | below |

### The 65 that were neither met nor buildable

| Need | Asks | Nearest thing that can be tested now |
|---|---|---|
| Your device and key | 18 | the same path as a real process in the sandbox: #425, #456, #462 |
| Real buyers, payments, outcomes | 12 | the business loop on fixtures: #453, #418 |
| A ruling only you can give | 7 | the requests below |
| A Mac, second machine, off-site store or time-stamp service | 5 | the same contract against a local stand-in |
| A grant for real accounts or a purchase | 4 | the same gate against a sandbox site: #512 |
| Provider keys and a spend limit | 3 | real SDKs against a local mock server |
| A consenting worker | 1 | the roster on fixtures: #475 |
| Source files not mounted here | 1 | read the organ repositories where they are mounted |
| **Wrongly classed as external** | 1 | S24.A2 waits on bubblewrap, which CI runners have: #465 |
| Standing rules | 13 | extend each guard to the surface it does not cover |

## Baseline for the principal metric

"Verified, founder-aligned, integrated institutional capabilities delivered per unit of time", counted as asks met on
the line at their required tier: **1 in 48 days**. Of the 83 met, 13 are proven in a real running Body. This count
misses useful merges that closed no ask, and depends on the map being kept current, so read it beside the 56 waiting.
No target is set. Not measured yet: duplicated effort, compute cost, and regressions per merge.

## Decisions that need you

1. S57.A2: does a truthful "blocked" result count toward VEPMC?
2. S52.A3: which worker confinement should you experience by default?
3. S28.A5: may your phone issue goals, or only approve?
4. S51.A3: may the organs adopt the shared boundary package on their main branches?
5. S36.A1: sign the integrity authorization that #182 waits for?
6. S50.A5 and S68.A5: may a physical consequence class be designed?
7. WU-09: do you want the [bounded write grant](WU-09-AUTHORIZATION-REQUEST-2026-12-23.md)?
