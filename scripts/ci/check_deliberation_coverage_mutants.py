"""Directive section 65: each guard of the two-pass coverage check must fail a behavioural test when removed.

Each mutant runs in a scratch copy of the tree. The vendored validator is mutated there too, for the checks its own gate
(check_deliberation_record_mutants.py) does not remove; its pinned bytes in this tree are not touched.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

C, V = "tools/deliberation_coverage.py", "tools/collaboration_protocol/scripts/validate_deliberation.py"
TESTS = "tests/unit/test_deliberation_coverage.py"
MUTANTS = [
    # reading the directive
    (C, "only a heading worded like today's ends the section", 'if re.match(r"\\d+\\. [A-Z]{2}", line):',
     'if re.match(r"\\d+\\. FAILURE", line):'),
    (C, "copies of the section may disagree", 'any(copy != copies[0] for copy in copies)', 'False'),
    (C, "an empty or repeated list is accepted", 'if not items or len(set(items)) != len(items):', 'if False:'),
    (C, "a missing source is not the stated error", 'except (OSError, UnicodeDecodeError) as exc:\n        raise DirectiveError',
     'except UnicodeDecodeError as exc:\n        raise DirectiveError'),
    # who must carry the block
    (C, "the start date moves a day", 'REQUIRED_FROM = date(2027, 1, 5)', 'REQUIRED_FROM = date(2027, 1, 6)'),
    (C, "an undated new record escapes", 'return not dates or max(dates)', 'return bool(dates) and max(dates)'),
    (C, "an old date beside the new one exempts", 'max(dates) >= REQUIRED_FROM', 'min(dates) >= REQUIRED_FROM'),
    (C, "a folder's date counts as the file's", 'Path(rel).name):', 'rel):'),
    (C, "a longer number counts as a date", '(\\d\\d)(?!\\d)"', '(\\d\\d)"'),
    (C, "a listed name exempts in any folder", 'if rel in UNDATED_BEFORE_THE_RULE:',
     'if Path(rel).name in {Path(p).name for p in UNDATED_BEFORE_THE_RULE}:'),
    (C, "the undated list grows", 'UNDATED_BEFORE_THE_RULE = frozenset({', 'UNDATED_BEFORE_THE_RULE = frozenset({"docs/new.json",'),
    (C, "a link borrows its target's name", 'Path(os.path.abspath(given if args.records else ROOT / given))',
     'Path(given if args.records else ROOT / given).resolve()'),
    (C, "a partial block in an exempt record passes", 'applies = applies or carries_block(json.loads(text))', 'json.loads(text)'),
    # finding the records
    (C, "a record is found only by its name", '{"pass_1", "pass_2"} <= set(_as_dict(json.loads(text)))', 'False'),
    (C, "a record beside the validator is hidden", 'rel == VALIDATOR_SCHEMA', 'rel.startswith("tools/collaboration_protocol/")'),
    # what a block must hold
    (C, "a missing block passes", 'if not isinstance(block, dict):', 'if block is None:\n            continue\n        if not isinstance(block, dict):'),
    (C, "a missing item passes", ' for item in wanted if item not in block]', ' for item in wanted if False]'),
    (C, "an unknown item passes", ' for key in block if key not in wanted]', ' for key in block if False]'),
    (C, "an item may be given twice", 'if len(out) != len(pairs):', 'if False:'),
    (C, "an answer may carry other keys", 'if keys not in ({"finding", "reference"}, {"not_applicable"}):',
     'if not keys & {"finding", "not_applicable"}:'),
    (C, "a boilerplate finding passes", 'if len(own) < MIN_OWN_WORDS:', 'if not text:'),
    (C, "stock words count as a finding", ' - words(item) - STOCK)', ' - words(item))'),
    (C, "the item's own name hides a copy", ' - words(item) - STOCK)', ' - STOCK)'),
    (C, "an invisible character splits a word", ' if unicodedata.category(c) != "Cf")', ')'),
    (C, "one text may answer two items", 'elif own in seen:', 'elif False:'),
    (C, "a reference may name nothing", 'and answer["reference"] in known)', ')'),
    (C, "the four always-answered items may be waved away", 'if "not_applicable" in keys and item in ALWAYS_ANSWERED:', 'if False:'),
    (C, "a pass may wave everything away", 'if answers and all(', 'if False and all('),
    (C, "empty evidence passes", 'if not _as_list(record.get("evidence")):', 'if False:'),
    (C, "an unreadable new record is not refused", '{exc}"] if applies else None', '{exc}"] if False else None'),
    (C, "a refusal does not fail the command", 'return int(bool(counts["REFUSED"]))', 'return 0'),
    # the vendored validator's own checks that section 65 also names
    (V, "a comparison may be skipped", '                require_nonempty(\n                    comparisons, field, f"{path}.comparisons", errors\n                )',
     '                pass'),
    (V, "a possible rollback needs no steps", 'minimum=1 if possible is True else 0', 'minimum=0'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "deliberation-coverage-mutants-", purge_dirs=("tools", "tests")))
