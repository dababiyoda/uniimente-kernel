# Operational slice: pre-registration of the third case (2026-12-23)

Committed before rulebook language 2 (`greg/case_language.py`) exists, before the case-3 specification exists, and
before any case-3 document, label, rulebook or baseline has been written. Everything named here is synthetic.

**Why a third case.** Case 2 needed no product line, but its rulebook grew to 2199 generated lines that serve one
contract's schedule and draws 1 to 6 ([RESULT-case-2.md](RESULT-case-2.md)), it had no duplicate state, it asked for
facts no outcome depended on, and a second case under one contract reference could never be paid (probe P2). Language 2
is built against those recorded gaps. Case 2 is therefore development material for it, and only a case nobody has seen
can test it.

**Case 3.** A transport provider's monthly invoice to a payer for non-emergency medical trips: many trips on one
invoice, each checked against the payer's authorizations and the driver's logs. The number of trips varies between
cases.

**Who writes what, and what they may see**

| Artifact | Writer | May read |
| --- | --- | --- |
| SPEC.md, twelve case folders, LABELS.json | worker A | this section and "Document form" only; no repository |
| `baseline.py`, a single-purpose script | worker B | SPEC.md and one unlabelled clean folder; no repository, no labels, no other case |
| `rulebook.json`, `request_case_3_grading.py` | the builder of language 2 | SPEC.md and the same clean folder; labels and the other folders stay sealed until both files are committed |

**Document form (told to worker A).** Plain text, `key: value` lines plus free text. A field of one item among many is
written `<item id> <field>: <value>`. A bank statement is a CSV file. A document may be absent, empty or unreadable.

**Measures**

1. Product lines changed between the commit that seals the rulebook and the case-3 result. Target 0.
2. Per case: eligibility, route, deciding rules, missing facts, payment status, against the labels, for GREG and for
   the baseline, by one grading translation fixed before the labels are opened.
3. Unknowns a label names that are reported as a pass or a fail, for each. Target 0.
4. Rulebook lines, and whether it names any instance (a trip, an authorization, a month). Target: no instance named.

**Success:** measures 1, 3 and 4 at target, and measure 2 no worse than the baseline on eligibility and route.
**Failure is recorded, not repaired:** a rulebook or product change after the labels are opened is reported as a
separate, later number and never replaces the first one.

**Not claimed:** that the specification describes any real payer, program or regulation; external validation; any
payment. The three writers are model sessions of one family, so their mistakes may be correlated.

## Seal (added with the rulebook; the text above is unchanged)

| Sealed item | sha256 |
| --- | --- |
| SPEC.md | `0b53bbb392aa9bc3ad7b320e2568dbcb58ae6efb357f6354b757aae75cbb81f9` |
| LABELS.json | `5dd9a4ae5b03059fac5e0daa760909222cfbfdb8e76171f66aa5eff931a3ede0` |
| case folders (`find cases -type f \| LC_ALL=C sort \| xargs sha256sum \| sha256sum`) | `e682f6c991582817fa75ece042e71a8c1b2539eb0ae6d68c3372fa0368f5b5c2` |
| rulebook.json | `9ad76aad3499a7d5a780e3c90707456fc9755761f55635132c614249888709d8` |
| request_case_3_grading.py | `462d1e1e64e9ff187d08614e29285f675854bf4a4546954691dba49e3b127e95` |

**Product code changed after the specification was read and before this seal** (0dce88cb to this commit):
4 files changed, 211 insertions(+), 32 deletions(-). It added list facts, contests over any named fact,
`sum_known`, one reading of a document that contradicts itself, and a statement match that must stand alone. The
target of measure 1 starts at this seal, as registered; these lines are the cost the specification had before it.
