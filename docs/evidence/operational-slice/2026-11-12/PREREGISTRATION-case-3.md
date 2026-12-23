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
