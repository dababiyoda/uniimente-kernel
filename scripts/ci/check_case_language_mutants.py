"""Each decision point of rulebook language 2 (greg/case_language.py, and the lines of greg/cases.py,
greg/business_loop.py and greg/templates.py it relies on) must fail a behavioural test in
tests/unit/test_greg_case_language.py when removed: three-valued reading, an unread document never read as empty,
contests, the duplicate state, one posting settling one case, and what a rulebook is refused for when it is signed.

    python scripts/ci/check_case_language_mutants.py

Mutants run in a scratch copy (scripts/ci/mutation_harness.py). Exit status 1 if one survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

TESTS = "tests/unit/test_greg_case_language.py"
LANGUAGE, CASES, LOOP, TEMPLATES = "greg/case_language.py", "greg/cases.py", "greg/business_loop.py", "greg/templates.py"
# (name, target, old, new)
MUTANTS = [
    ("an unknown beside no settling value reads as true", LANGUAGE,
     'return (_merge(unknown) if unknown else not dominant), reads', 'return not dominant, reads'),
    ("a known false waits on an unknown beside it", LANGUAGE,
     '        if settled:\n            return dominant,', '        if settled and len(settled) == len(seen):\n            return dominant,'),
    ("a decided rule reports every item it read", LANGUAGE,
     'return dominant, {k: v for r in settled for k, v in r.items()}',
     'return dominant, {k: v for _, r in seen for k, v in r.items()}'),
    ("a document that lists nothing is an empty list", LANGUAGE,
     'if not table["rows"] and not spec.get("may_be_empty"):', 'if False:'),
    ("a required document not on file lists nothing", LANGUAGE,
     'table.update({"state": "absent"} if not doc["required"] else', 'table.update({"state": "absent"} if True else'),
    ("given() answers for a document nobody could read", LANGUAGE,
     'if isinstance(value, Unknown) and value.silent and not', 'if isinstance(value, Unknown) and not'),
    ("a line written twice keeps its last value", LANGUAGE,
     '            if before is not None and not (before', '            if False and not (before'),
    ("a sum skips an item whose filter is unknown", LANGUAGE,
     'unknown = [k for k, _, _ in seen if isinstance(k, Unknown)] + \\', 'unknown = [] + \\'),
    ("a sum skips an item whose value is unknown", LANGUAGE,
     '([] if name == "count" else [b for _, _, (b, _) in seen if isinstance(b, Unknown)])', '[]'),
    ("sum_known waits like sum", LANGUAGE,
     '            seen = [s for s in seen if not isinstance(s[0], Unknown) and not isinstance(s[2][0], Unknown)]',
     '            pass'),
    ("halves are rounded to even", LANGUAGE, 'rounding=decimal.ROUND_HALF_UP', 'rounding=decimal.ROUND_HALF_EVEN'),
    ("evaluation has no ceiling", LANGUAGE, 'if self.steps > MAX_STEPS:', 'if False:'),
    ("an iteration's name may hide a fact", LANGUAGE,
     'if variable in scope or variable in self.facts or variable in self.tables or variable in self.values:', 'if False:'),
    ("two kinds of value may be compared", LANGUAGE,
     '        if a is not None and b is not None and a != b:\n            self.refuse', '        if False:\n            self.refuse'),
    ("anything Python parses is in the language", LANGUAGE, '            if not isinstance(part, ALLOWED):', '            if False:'),
    ("a rule turning on a contest reads as failed", LANGUAGE,
     '        if "met" in by and "not_met" in by:', '        if False:'),
    ("a contest that changes nothing disputes the rule", LANGUAGE,
     '        if len(by) == 1 and "unknown" not in by:', '        if len(seen) == 1 and "unknown" not in by:'),
    ("a contest record that cannot be read is ignored", LANGUAGE,
     '            self.blocked = ids\n            return []', '            return []'),
    ("a contest whose subject cannot be read is ignored", LANGUAGE,
     '                self.blocked = about\n                return []', '                continue'),
    ("a settlement reads the printed value of a contested fact", LANGUAGE,
     '        for at, value in self.settled.items():', '        for at, value in ():'),
    ("contests are signed unchecked", LANGUAGE,
     '            raise CapabilityError("contested names a list', '            CapabilityError("contested names a list'),
    # the states
    ("a duplicate evaluates the rules all the same", CASES,
     '**({"state": "not_evaluated", "facts_used": {}} if is_duplicate else', '**({"state": "not_evaluated", "facts_used": {}} if False else'),
    ("an undecided duplicate question does not hold the case", CASES,
     '        "undetermined" if waits_first else \\\n', ''),
    ("a disputed rule still counts as failed", CASES,
     '            rule["state"] = "disputed"      #', '            pass      #'),
    ("a payment is read for a case that is not eligible", CASES,
     '    if two and (eligibility != "eligible" or disputes or disputes_unknown):', '    if False:'),
    ("a contradiction inside one document is a conflict to be held", CASES,
     '    if once and not spec.get("many")', '    if False and not spec.get("many")'),
    ("language 1 silently carries language 2 parts", CASES, '    if language == 1 and (used := ', '    if False and (used := '),
    ("a written refusal beside an absent file reads as nothing on file", CASES,
     '    if files and not used:', '    if files:'),
    # several cases under one reference
    ("a later case of the reference is a duplicate of an earlier one", CASES,
     'if theirs is not None and tuple(map(reference_key, theirs)) == wanted:',
     'if theirs is not None and reference_key(theirs[0]) == wanted[0]:'),
    ("a posting another case settled is counted again", CASES,
     '                          **({"claimed_rows": claimed} if claimed else {}),\n', ''),
    ("the appraiser cannot read another case's receipts", CASES,
     '    find = journal.find if hasattr(journal, "find") else journal.ledger.find', '    find = journal.find'),
    ("a claimed posting takes every identical one with it", LOOP, '            claimed[digest] -= 1\n', ''),
    ("a posting dated before the work settles it", LOOP,
     '        if dated is not None and dated < not_before:', '        if False:'),
    ("a posting whose date cannot be read matches", LOOP, '        if not_before and dated is None:', '        if False:'),
    ("a row that could be this case's does not leave the match open", LOOP, '    if open_rows:', '    if False:'),
    ("a file without a header row is a statement", LOOP,
     '(reader.fieldnames or []) if alone else columns.values()', 'columns.values()'),
    ("a duplicate may also be asked to be declined", TEMPLATES,
     '["eligible"], ["packet_current", *first],', '["eligible"], ["packet_current"],'),
]


if __name__ == "__main__":
    raise SystemExit(run([(target, name, old, new) for name, target, old, new in MUTANTS], TESTS,
                         "greg-case-language-mutants-"))
