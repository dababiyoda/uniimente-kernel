"""Directive section 65: each guard of the two-pass coverage check must fail a behavioural test when removed.

Each mutant runs in a scratch copy of the tree. The vendored validator is mutated there too, for the checks its own gate
(check_deliberation_record_mutants.py) does not remove; its pinned bytes in this tree are not touched.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
C, V = "tools/deliberation_coverage.py", "tools/collaboration_protocol/scripts/validate_deliberation.py"
TESTS = "tests/unit/test_deliberation_coverage.py"
MUTANTS = [
    # reading the directive
    ("only a heading worded like today's ends the section", C, 'if re.match(r"\\d+\\. [A-Z]{2}", line):',
     'if re.match(r"\\d+\\. FAILURE", line):'),
    ("copies of the section may disagree", C, 'any(copy != copies[0] for copy in copies)', 'False'),
    ("an empty or repeated list is accepted", C, 'if not items or len(set(items)) != len(items):', 'if False:'),
    ("a missing source is not the stated error", C, 'except (OSError, UnicodeDecodeError) as exc:\n        raise DirectiveError',
     'except UnicodeDecodeError as exc:\n        raise DirectiveError'),
    # who must carry the block
    ("the start date moves a day", C, 'REQUIRED_FROM = date(2027, 1, 5)', 'REQUIRED_FROM = date(2027, 1, 6)'),
    ("an undated new record escapes", C, 'return not dates or max(dates)', 'return bool(dates) and max(dates)'),
    ("an old date beside the new one exempts", C, 'max(dates) >= REQUIRED_FROM', 'min(dates) >= REQUIRED_FROM'),
    ("a folder's date counts as the file's", C, 'Path(rel).name):', 'rel):'),
    ("a longer number counts as a date", C, '(\\d\\d)(?!\\d)"', '(\\d\\d)"'),
    ("a listed name exempts in any folder", C, 'if rel in UNDATED_BEFORE_THE_RULE:',
     'if Path(rel).name in {Path(p).name for p in UNDATED_BEFORE_THE_RULE}:'),
    ("the undated list grows", C, 'UNDATED_BEFORE_THE_RULE = frozenset({', 'UNDATED_BEFORE_THE_RULE = frozenset({"docs/new.json",'),
    ("a link borrows its target's name", C, 'Path(os.path.abspath(given if args.records else ROOT / given))',
     'Path(given if args.records else ROOT / given).resolve()'),
    ("a partial block in an exempt record passes", C, 'applies = applies or carries_block(json.loads(text))', 'json.loads(text)'),
    # finding the records
    ("a record is found only by its name", C, '{"pass_1", "pass_2"} <= set(_as_dict(json.loads(text)))', 'False'),
    ("a record beside the validator is hidden", C, 'rel == VALIDATOR_SCHEMA', 'rel.startswith("tools/collaboration_protocol/")'),
    # what a block must hold
    ("a missing block passes", C, 'if not isinstance(block, dict):', 'if block is None:\n            continue\n        if not isinstance(block, dict):'),
    ("a missing item passes", C, ' for item in wanted if item not in block]', ' for item in wanted if False]'),
    ("an unknown item passes", C, ' for key in block if key not in wanted]', ' for key in block if False]'),
    ("an item may be given twice", C, 'if len(out) != len(pairs):', 'if False:'),
    ("an answer may carry other keys", C, 'if keys not in ({"finding", "reference"}, {"not_applicable"}):',
     'if not keys & {"finding", "not_applicable"}:'),
    ("a boilerplate finding passes", C, 'if len(own) < MIN_OWN_WORDS:', 'if not text:'),
    ("stock words count as a finding", C, ' - words(item) - STOCK)', ' - words(item))'),
    ("the item's own name hides a copy", C, ' - words(item) - STOCK)', ' - STOCK)'),
    ("one text may answer two items", C, 'elif own in seen:', 'elif False:'),
    ("a reference may name nothing", C, 'and answer["reference"] in known)', ')'),
    ("the four always-answered items may be waved away", C, 'if "not_applicable" in keys and item in ALWAYS_ANSWERED:', 'if False:'),
    ("a pass may wave everything away", C, 'if answers and all(', 'if False and all('),
    ("empty evidence passes", C, 'if not _as_list(record.get("evidence")):', 'if False:'),
    ("an unreadable new record is not refused", C, '{exc}"] if applies else None', '{exc}"] if False else None'),
    ("a refusal does not fail the command", C, 'return int(bool(counts["REFUSED"]))', 'return 0'),
    # the vendored validator's own checks that section 65 also names
    ("a comparison may be skipped", V, '                require_nonempty(\n                    comparisons, field, f"{path}.comparisons", errors\n                )',
     '                pass'),
    ("a possible rollback needs no steps", V, 'minimum=1 if possible is True else 0', 'minimum=0'),
]


def run(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", TESTS], cwd=repo,
                          env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=300)


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory(prefix="deliberation-coverage-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        base = run(repo)
        if base.returncode != 0:
            print("BASELINE_RED: the tests fail unmutated; no mutant is judged")
            print(base.stdout[-2000:])
            return 1
        for name, target, old, new in MUTANTS:
            path = repo / target
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print("STALE", name)
                bad += 1
                continue
            path.write_text(original.replace(old, new), encoding="utf-8")
            result = run(repo)
            caught = (result.returncode == 1 and f"FAILED {TESTS}::" in result.stdout
                      and "ERROR collecting" not in result.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name, flush=True)
            bad += not caught
            path.write_text(original, encoding="utf-8")
    print(f"{len(MUTANTS)} mutants, {bad} survived or stale")
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
