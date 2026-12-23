# Operational slice, case 3 and rulebook language 2 (2026-12-23)

**SYNTHETIC — not a real party.** No payment rail, network or outside party was touched. Body tests sign with a test
key, not the founder's. The protocol is [PREREGISTRATION-case-3.md](../2026-11-12/PREREGISTRATION-case-3.md).

## Result

A kind of case GREG had never seen, a monthly invoice of medical trips, was decided from a 72-line rulebook. On the
twelve withheld folders **every field matches the label**, and so does the single-purpose baseline: **a tie**.

| Field (12 folders) | GREG | Baseline |
| --- | --- | --- |
| Eligibility | 12 | 12 |
| Route | 12 | 12 |
| Deciding rules | 12 | 12 |
| All ten rule outcomes | 12 | 12 |
| Missing facts | 12 | 12 |
| Payment status | 12 | 12 |
| Unknowns reported as a pass or a fail | 0 | 0 |

| Measure | Target | Result |
| --- | --- | --- |
| 1. Product lines changed from the seal to the result | 0 | **0** |
| 2. No worse than the baseline on eligibility and route | not worse | **equal** |
| 3. Unknowns reported as decided | 0 | **0** |
| 4. Rulebook lines; instances named | none named | **72 lines; none** (the baseline is 310 lines) |

**What this does not show.** The specification needed product code before the seal: 211 lines added and 32 removed
under `greg/` after it was read (lists, contests over any named fact, `sum_known`, a match that must stand alone). So
the pre-registered zero starts at the seal, not at the specification. Language 2 as a whole added 1,167 lines under `greg/`, paid once. A fourth case may need more. The tie means the
mechanism does not classify better than a script written for the task. What it adds is what the script lacks: a
rulebook the founder signs by digest, sources by file and line, a mission that stops at each person's act, packets, and
a separate appraiser. Specification, labels, baseline and rulebook all come from model sessions of one family.

## From the second case to the third

| | Case 2, language 1 | Case 2, language 2 (development, not held out) | Case 3, language 2 (withheld) |
| --- | --- | --- | --- |
| Rulebook | 2199 generated lines | 82 lines | 72 lines |
| Serves | one schedule, draws 1 to 6 | any schedule, any draw | any invoice of the kind |
| Eligibility and route | 11 of 12 | 12 of 12 | 12 of 12 |
| Rule outcomes | 100 of 108 | 108 of 108 | 120 of 120 |

Rulebooks that do not declare `"language": 2` are read as before: `measure_case2.py --json` is byte-identical.

## Beyond the twelve folders

`differential_case3.py` corrupts the folders at random and compares GREG with the baseline. In 800 readings (seeds 1
and 2) they never differ on eligibility, a rule outcome or payment status. They differ on the list of missing facts in
10 ([seed 1](differential-seed-1.jsonl), [seed 2](differential-seed-2.jsonl)):

- 8 where a whole list is missing. GREG names the list; the baseline also names other facts that could matter once it
  is known. SPEC.md supports either reading.
- 2 where GREG asks for one fact too many: a trip's authorization is missing, and GREG also names a missing limit of an
  authorization that trip might use. SPEC.md says only the authorization is named. **Open, low.**

## After the seal: three rounds of independent review of language 2

The result above is the sealed one and is not replaced. After it, a reviewer who did not write the code attacked
language 2 and reproduced **12 defects, 7 of them high**. A re-check of the fixes reproduced **9 more, 1 of them
high**, and a check of those fixes **4 more, 1 of them high**. None had changed a withheld case. All 25 are fixed; each
behaviour fix has a test that fails on the commit reviewed. The last four fixes have not been read by a second person:
the reviewer's own brute-force comparison was rerun on them (77,556 conditions, 23,388 of them with contests that share
some facts and not others; no wrong answer).

The worst were:

- One posting could settle two cases of one reference, when one of them signed no `case` or the statement was exported
  again with another column.
- A dispute that itself turned on a contested fact was dropped, and the case was released.
- A second contest over a fact replaced the first, and a document could contest what the ledger counts.
- A contest could turn a failed rule into a met one, by joining two unrelated contests that were then never read
  together.
- A sum cut short by the step budget was read as the whole sum, and the rule was decided.
- A long invoice (about 120 trips) could not be decided, and one long line could stall a reading for minutes.
- A mission that had delivered a packet before language 2 could deliver no further one.

| Measured again after the fixes | Result |
| --- | --- |
| Case 3, twelve folders | unchanged: 12 of 12 on every field, both arms, a tie |
| Case 2, language 1 | `measure_case2.py --json` byte-identical |
| 800 corrupted readings | byte-identical to the runs before the fixes |
| Product lines changed after the seal | **378 added, 151 removed** under `greg/`, none needed by a withheld case |

One fix was itself wrong and was undone: it held every rule that reads a contested list, where SPEC.md says a list
cannot be contested. The differential test showed it (6 readings in 800).

**Two rules changed for language 1 as well.** An amount of 10^21 or more, or with more than 20 decimal places, is no
amount. GREG reads its own packets up to 16 MiB; a document's ceiling stays 256 KiB.

**Limits kept.** If a new export gives a settled posting a different date, the claim does not follow it. A case too
large for the step budget is undecided, never guessed.

## Other gaps this closes

- A second draw under one contract reference can be settled (probe P2): a mission signs its `case`, and one posting
  settles one case. Shown on a body, appraised VERIFIED.
- No payment is read for a case that is not eligible (probe P1).
- A duplicate has its own state, route and person's step, and is never also declined.
- The packet's `Accepted:` line says what is on file beside what is not.

## Reproduce

```
PYTHONPATH=. python docs/evidence/operational-slice/2026-12-23/measure_case3.py
PYTHONPATH=. python docs/evidence/operational-slice/2026-12-23/differential_case3.py 400 1
python -m pytest tests/unit/test_greg_case_language.py tests/unit/test_greg_request_case_3.py
python scripts/ci/check_case_language_mutants.py
```
