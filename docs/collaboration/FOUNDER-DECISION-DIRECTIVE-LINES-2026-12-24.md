# Founder decision: credit 190 rechecked directive lines (2026-12-24)

**The founder's words, 2026-12-23:** "recheck the 407 lines, then credit them in one change".

**The decision is the merge.** `acceptance/directive.py` lets one change answer at most 20 lines, and refuses credit to a finished ask with no new test. This change does both on purpose, so its `directive-completion` check is red by design. No checker rule was changed.

- **Merge:** lines no ask answers fall from 655 to 465. Finished asks stay at 83 of 272: nothing is claimed as newly built.
- **Do not merge:** nothing changes. To drop some lines, name them.

## What the recheck found

| Verdict | Lines | Credited |
| --- | --- | --- |
| Holds: an ask of the line's own section covers it | 190 | yes |
| Too loose: the ask is broader, or its test never touches the item | 119 | no |
| Covered only by another section's ask, which the map cannot name | 78 | no |
| Passed by the reader, held back by the author | 20 | no |

Four readers split the 407 and were told to look for loose matches. They read the code and tests and ran none. The author then read the evidence for every line that would close at once. All were agents of one session, not outside readers. Each verdict and its reason is beside its line in `acceptance/directive-line-audit.json`.

## What merging does to the 190

**152 attach to an ask that is still open.** They stay unfinished until that ask is met.

**38 close at once,** because the ask is already met and a cited test fails without that item:

| Ask | Lines |
| --- | --- |
| S6.A2 | supersedes that intended effect; abandons it; an old implementation was wrong |
| S9.A1 | organism; egregore; morphogenesis; cells; tissues; organs; nervous system; immune system; metabolism; regeneration; healing; embodiment; immortality |
| S12.A1 | hardware |
| S20.A2 | Do not merely connect products or repositories |
| S30.A1 | what should be changed |
| S31.A1 | APIs |
| S41.A1 | identity; legitimate refusal |
| S45.A3 | preserve corrections |
| S57.A1 | a real founder-authorized mission; legitimate founder identity; approval boundaries respected; evidence sufficient for appraisal; simulated missions |
| S60.A1 | evidence; alternatives; costs; expected effect; uncertainty; authority requirements |
| S64.A1 | did it work; did it remain inside authority; did recovery work; did evidence match reality? |

The 13 lines under S9.A1 rest on a test that #543 adds, so this change comes after #543.

## Undo

Revert the commit. The map returns to 655 unanswered lines; no code or test depends on it.
