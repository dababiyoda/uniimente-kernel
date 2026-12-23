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
