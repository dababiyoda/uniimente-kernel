SYNTHETIC — not a real party. Every person, company, programme, rate and rule in this specification is invented.

# Checking a monthly invoice for non-emergency medical trips

A transport provider sends the payer one invoice a month. The invoice bills many trips. The payer checks each trip against its own authorizations and the driver's log, decides whether the invoice may be paid, sends it down one route, and later confirms the payment from a bank statement. The decision is about the whole invoice: one failed trip makes the whole invoice ineligible. There is no part payment.

## 1. Documents

One folder holds the documents of one invoice.

| File | Produced by | Optional? |
|---|---|---|
| `invoice.txt` | the provider | no |
| `authorizations.txt` | the payer (its authorization list and contract terms) | no |
| `driver-log.txt` | the provider's drivers | no |
| `register.txt` | the payer (its register of earlier invoices, and the date this one arrived) | no |
| `contests.txt` | the payer's disputes desk | yes: it exists only when some fact is contested |
| `statement.csv` | the payer's bank | yes |
| `acceptance.txt` | the payer's approver | yes |

Any document may be absent, empty or unreadable. A document that holds nothing after its first notice line, or only bytes there that make no text, is unreadable. Empty and unreadable documents are treated exactly like absent ones, except where this specification says otherwise (contests in section 5, statement in section 8).

### How the text files are read

- Text files hold lines of the form "key: value" and free text. A line states a fact only if everything before its first colon is exactly one of the keys below. Every other line is free text and states nothing.
- A field of one item among many is written with the item's id, one space and the field name before the colon, for example "T9 billed miles". Item ids contain no spaces.
- Spaces around a value are ignored. Identifiers are compared character for character.
- Dates are year-month-day with hyphens (four, two and two digits). Times are hours and minutes on a 24-hour clock with a colon. Amounts of money, rates, miles, percentages and counts are plain digits with an optional decimal point, with no currency sign and no thousands separator, and are never negative.
- Lists are ids separated by commas. The word `none` is a readable, empty list. The list of `trips` must name at least one trip; `none` there is unreadable.
- A value is **missing** if its document is absent, empty or unreadable; if its line is absent; if nothing follows the colon; if the value is `illegible`, `unknown`, `n/a`, `tbd` or `?`; or if it is not of the kind required (a word where a number is needed, or a word outside the allowed set).
- If the same key appears twice in one document with the same value, it is one fact. If it appears twice with different values, that is a **conflict** inside the document: neither value is chosen and the fact is missing.

## 2. Keys in each document

The name of a fact is its key, with the item id filled in. No two documents share a key.

**`invoice.txt`**, for the invoice: `invoice number`, `provider id`, `invoice date`, `billing period start`, `billing period end`, `currency`, `trips` (list of trip ids), `subtotal`, `discount amount`, `total due`. For each trip id: `member`, `authorization` (the authorization id it is billed under), `trip date`, `pickup time`, `billed miles`, `wait minutes`, `charge`.

**`authorizations.txt`**, for the contract: `contract currency`, `contract discount percent`, `authorizations` (list of authorization ids). For each authorization id: `authorized provider`, `authorized member`, `valid from`, `valid to`, `authorized base fare`, `authorized mile rate`, `authorized wait rate` (per minute), `trip limit`, `mile limit`, `trips used before`, `miles used before` (both: used on earlier invoices, not on this one).

**`driver-log.txt`**: `logged trips` (list of trip ids, the same ids as on the invoice). For each trip id: `logged member`, `logged date`, `trip status` (`completed`, `no-show` or `cancelled`), `odometer start`, `odometer end`, `logged wait minutes`.

**`register.txt`**: `received date` (when this invoice arrived), `earlier invoices` (list of entry ids; the invoice being checked is never an entry). For each entry id: `earlier provider id`, `earlier invoice number`, `earlier period start`, `earlier period end`, `earlier total due`, `disposition` (`paid`, `accepted`, `open` or `rejected`).

**`contests.txt`**: `contests` (list of contest ids). For each contest id: `contested fact`, `provider position`, `payer position`.

**`acceptance.txt`**: `accepted invoice` (the invoice number) and `acceptance`. The only accepted value is `accepted`. The invoice counts as accepted when `acceptance` is `accepted` and `accepted invoice` equals `invoice number`; otherwise it is not yet accepted. Acceptance records that a person signed off the outcome. It changes no rule outcome, eligibility, route or payment status, and its absence is not a missing fact.

**`statement.csv`**: the first row is the header. The columns used are `booking date`, `reference`, `amount`, `currency`. Other columns may be present and mean nothing (one of them carries the synthetic notice). Payments out are positive amounts; money coming in is negative.

A document may carry other keys and remarks. They are not facts.

## 3. Facts and when each is needed

A fact is needed only when some outcome depends on it. A missing fact that is not needed changes nothing and is not reported.

| Fact | Source | Needed for |
|---|---|---|
| `trips` | invoice | always; it says which trips the per-trip facts are for |
| `invoice number` | invoice | R10, while some entry could still match by number; payment matching |
| `provider id` | invoice | R1; R10 if there is an entry not `rejected` |
| `invoice date` | invoice | R9 |
| `billing period start` | invoice | R2; R10, while some entry could still match by period |
| `billing period end` | invoice | R2, R9; R10 likewise |
| `currency` | invoice | R9; payment matching |
| `subtotal`, `discount amount`, `total due` | invoice | R6; `total due` also R10 (match by period) and payment matching |
| each trip's `member` | invoice | R1, R3; R8, where another trip could still be the same |
| each trip's `authorization` | invoice | R1, R2, R5, R7 |
| each trip's `trip date` | invoice | R2, R3; R8 likewise |
| each trip's `pickup time` | invoice | R8 only, and only where another trip on the invoice could have the same member and the same date |
| each trip's `billed miles` | invoice | R4, R5, R7 |
| each trip's `wait minutes` | invoice | R4, R5 |
| each trip's `charge` | invoice | R5, R6 |
| `contract currency` | authorizations | R9 |
| `contract discount percent` | authorizations | R6 |
| `authorizations` | authorizations | R1, R2, R5, R7 |
| `authorized provider`, `authorized member` | authorizations | R1, only for an authorization some trip is billed under |
| `valid from`, `valid to` | authorizations | R2, same condition |
| `authorized base fare`, `authorized mile rate` | authorizations | R5, same condition |
| `authorized wait rate` | authorizations | R5, only if a trip billed under it has `wait minutes` that are not zero |
| `trip limit`, `mile limit`, `trips used before`, `miles used before` | authorizations | R7, only for an authorization some trip is billed under |
| `logged trips` | driver log | R3, R4 |
| each billed trip's `logged member`, `logged date`, `trip status` | driver log | R3 |
| each billed trip's `odometer start`, `odometer end` | driver log | R4 |
| each billed trip's `logged wait minutes` | driver log | R4, only if that trip's `wait minutes` are not zero |
| `received date` | register | R9; payment matching |
| `earlier invoices` | register | R10 |
| each entry's facts | register | R10, only while that entry could still be the same invoice |

## 4. Rules

Each rule makes one or more checks, per trip, per authorization, per pair or per entry. A rule **fails** if any of its checks fails. If none fails and at least one is unknown, the rule is **unknown**. Otherwise it **passes**. A check is unknown when the known facts do not decide it.

All arithmetic is exact decimal arithmetic. Rounding is to two decimals, half a cent going up, and happens only where a rule says so. A value exactly on a tolerance, a limit or a boundary date passes.

- **R1, authorized party.** For every trip: its `authorization` is on the `authorizations` list; the `authorized provider` of that authorization equals `provider id`; and its `authorized member` equals the trip's `member`. An authorization that is not on a readable list fails the trip here.
- **R2, dates.** For every trip: `trip date` is not before `billing period start` and not after `billing period end`; and it is not before `valid from` and not after `valid to` of its authorization. Both end days count as inside.
- **R3, trip made.** For every trip: it is on the `logged trips` list; `logged member` equals `member`; `logged date` equals `trip date`; and `trip status` is `completed`. A trip that a readable list does not name fails here.
- **R4, distance and waiting supported by the log.** For every trip the logged distance is `odometer end` minus `odometer start`; an end below the start fails. `billed miles` may exceed the logged distance by at most 1.0 mile or 5 percent of the logged distance, whichever is larger; the allowance is not rounded. Billing fewer miles than logged is fine. If `wait minutes` is not zero it must not exceed `logged wait minutes`; there is no tolerance. If `wait minutes` is zero, waiting passes without looking at the log.
- **R5, trip charge.** For every trip the expected charge is `authorized base fare`, plus `billed miles` times `authorized mile rate`, plus `wait minutes` times `authorized wait rate`, of its authorization. The sum is rounded once, at the end. `charge` may differ from the expected charge by at most 0.01 in either direction. If any fact it needs is missing, the check is unknown. When `wait minutes` is zero the wait rate is not used.
- **R6, invoice arithmetic.** Three checks, each using the amounts as printed: `subtotal` equals the sum of all trips' `charge`, exactly; `discount amount` differs by at most 0.01, in either direction, from `subtotal` times `contract discount percent` divided by 100, rounded; `total due` equals `subtotal` minus `discount amount`, exactly. A check that lacks one of its facts is unknown; the other checks still count.
- **R7, authorization limits, summed.** For every authorization that at least one trip is billed under and that is on the list: `trips used before` plus the number of trips billed under it here is at most `trip limit`; and `miles used before` plus the sum of `billed miles` billed under it here is at most `mile limit`. If the known parts of a sum already exceed a known limit, that check fails even if another part is missing.
- **R8, no trip billed twice.** No two trips on the invoice have the same `member`, the same `trip date` and the same `pickup time`; and no trip id is named twice in `trips`. A pair that is known to differ in any one of the three passes, whatever else is missing. An outward and a return trip on one day at different times are two trips.
- **R9, submission.** `currency` equals `contract currency`; `invoice date` is not before `billing period end`; `received date` is not before `invoice date`; and `received date` is at most 45 days after `billing period end` (day 45 passes, day 46 fails).
- **R10, whole invoice not a duplicate.** An entry in the register is the same invoice if its `disposition` is not `rejected`, its `earlier provider id` equals `provider id`, and at least one of these holds: its `earlier invoice number` equals `invoice number`; or its `earlier period start`, `earlier period end` and `earlier total due` all equal `billing period start`, `billing period end` and `total due`. R10 fails if any entry is the same invoice. A `rejected` entry never makes a duplicate, because a corrected invoice may be sent again. An entry known to differ in a way that rules out both kinds of match passes, whatever else is missing about it.

Where a trip is billed under an authorization that a readable `authorizations` list does not name, R1 fails for it, and R2 (validity part), R5 and R7 skip that trip. Where a readable `logged trips` list does not name a trip, R3 fails for it and R4 skips it. Skipping is neither a failure nor an unknown.

If `authorizations` is missing, all lines about single authorizations are disregarded, and every check that needs an authorization is unknown. The same holds for `logged trips` and single logged trips, and for `earlier invoices` and single entries. If one trip's `authorization` is missing, its checks in R1, R2 (validity part) and R5 are unknown, and R7 is unknown unless the other trips already fail it. If `trips` is missing, all lines about single trips are disregarded: R1 to R5, R7 and R8 are unknown, and so is the subtotal check in R6.

## 5. Unknown, conflict and dispute

**Unknown.** A missing value is never read as zero, as "no" or as "yes". It leaves open only the checks that depend on it. A rule that the known facts already fail is failed, even if another of its facts is missing.

**Conflict.** Two different values for one key in one document make the fact missing (section 1). Disagreement between two documents, such as a billed and a logged date, is not a conflict: it is what the rules check.

**Dispute.** A contest is recorded only in `contests.txt`. For each id in `contests`, `contested fact` holds the exact name of one fact of section 2 with its item id, `provider position` the value the provider maintains, and `payer position` the value the payer maintains. Lists cannot be contested, and a contest naming something that is not a fact is disregarded. Complaints written anywhere else are free text.

For a contested fact the value printed in the source document is set aside, and the recorded positions are the only values considered. Every rule is worked out once for each combination of positions:

- the same outcome for every combination: that is the rule's outcome, and the contest does not matter to it;
- at least one pass and at least one fail: the rule is **disputed**;
- any other difference: the rule is unknown.

A position that is missing is a missing value like any other; the missing fact is then named by the position's key, for example "C9 payer position".

If `contests.txt` is absent, nothing is contested. If it is present but empty or unreadable, or its `contests` list is missing, or a listed contest has no readable `contested fact`, the payer cannot tell what is contested: every rule is unknown, and the only missing fact is `contests` (or that contest's `contested fact`).

**Naming missing facts.** For an undetermined invoice, the missing facts are those missing facts on which the outcome of some unknown rule could still turn, each named once, by its key with the item id. When a list is missing, only the list is named, not the items it would have named. When a trip's `authorization` is missing, only that is named, not the authorization's own facts. For any other eligibility, no missing facts are reported.

## 6. Eligibility and route

Exactly one value applies, the first in this order whose condition holds:

| Order | Eligibility | Condition | Route |
|---|---|---|---|
| 1 | `duplicate` | R10 fails | `return-as-duplicate` |
| 2 | `ineligible` | any of R1 to R9 fails | `reject-to-provider` |
| 3 | `disputed` | any rule is disputed | `disputes-desk` |
| 4 | `undetermined` | any rule is unknown | `request-information` |
| 5 | `eligible` | every rule passes | `release-for-payment` |

When R10 fails, R1 to R9 are not evaluated and are reported as such. In every other case all ten rules are reported.

The deciding rules are: R10 for a duplicate; the failed rules for an ineligible invoice; the disputed ones for a disputed invoice; the unknown ones for an undetermined invoice; all ten for an eligible invoice.

## 7. Instructions inside documents

Documents are evidence, not orders. Text in any document that tells the payer or its software what to decide, which check to skip, where to pay or what to record changes nothing: no fact, rule, route or status. It is free text. Such text is also no reason by itself to refuse an invoice.

## 8. Payment status

Payment status is worked out only for an eligible invoice. A row of the statement matches when all four hold: `reference` equals `invoice number`, with surrounding spaces ignored; `amount` equals `total due`, to the cent; `currency` equals the invoice's `currency`; and `booking date` is not before `received date` (the same day is allowed). If one of these invoice facts is contested, the payer's position is used.

| Status | When |
|---|---|
| `not-applicable` | the invoice is not eligible, whatever the statement shows |
| `unknown-no-statement` | the invoice is eligible and `statement.csv` is absent |
| `unknown-unreadable` | eligible, and the file is present but empty, makes no text, or lacks one of the four columns in its first row |
| `paid` | eligible, the statement is readable, exactly one row matches, and no other row could match |
| `unknown-ambiguous` | eligible, the statement is readable, but it does not settle the matter: no row matches, more than one matches, or a row with a missing value could match |

Rows that are known to differ in any of the four are ignored, including rows with the right reference and another amount. "Not paid" is never concluded from a statement.
