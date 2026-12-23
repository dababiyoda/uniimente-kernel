"""A request that lacks one input the founder can bound gets a bounded answer (Mind item 1, 2026-11-22).

Each mutant removes one part of the change in a scratch copy of the tree; a behavioral test must then fail. Bytecode
is never written and every __pycache__ is purged before each run, so no mutant is judged against a stale module.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_bounded_unknown.py"
STAFFING = f"{TESTS}::test_a_missing_staffing_target_names_the_values_that_would_overturn_the_answer"
WIDEST = f"{TESTS}::test_the_widest_disagreement_is_narrowed_first"
EXHAUSTIVE = f"{TESTS}::test_a_small_integer_range_is_computed_exhaustively"
STABLE = f"{TESTS}::test_a_range_the_answer_does_not_depend_on_is_a_conditional_recommendation"
UNNAMED = f"{TESTS}::test_bounds_that_do_not_name_what_is_missing_compute_nothing"
CARRIED = f"{TESTS}::test_malformed_bounds_are_refused[bounds0]"
ORDER = f"{TESTS}::test_malformed_bounds_are_refused[bounds1]"
BUDGET = f"{TESTS}::test_an_exhausted_budget_is_reported_and_never_read_as_coverage"
WHOLE_BOUNDS = f"{TESTS}::test_whole_number_bounds_on_a_continuous_input_are_not_an_integer_range"
WRITTEN = f"{TESTS}::test_a_whole_number_input_is_computed_at_whole_numbers_however_its_bounds_are_written"
DIAGNOSTIC = f"{TESTS}::test_a_diagnostic_that_moves_with_the_input_is_not_a_change_of_answer"
NO_ANSWER = f"{TESTS}::test_a_range_with_no_answer_in_it_is_not_called_the_same_answer"
C = "greg/cognition/compiler.py"
MUTANTS = [
    ("bounds are accepted and ignored: the request only abstains (the behaviour before this change)", C,
     '            if "bounds" in body:\n                [(name, (low, high))]',
     '            if False:\n                [(name, (low, high))]', STAFFING),
    ("the bounded runs leave the unknown out of the data", C,
     '"data": {**body["data"], name: value},', '"data": body["data"],', STAFFING),
    ("the first disagreement is bisected, not the widest", C,
     "split = max(open_, key=lambda ab: ab[1] - ab[0])", "split = open_[0]", WIDEST),
    ("a small integer range is bisected instead of computed whole", C,
     "exhaustive = integer and high - low + 1 <= BOUNDED_RUNS", "exhaustive = False", EXHAUSTIVE),
    ("agreeing bounds are read as agreement everywhere (no interior points)", C,
     "            for i in range(1, 4):\n", "            for i in range(1, 1):\n", STABLE),
    ("bounds on an input no method lacks still spend runs", C,
     'if any(m["missing_inputs"] == [name] and not m.get("part") for m in missing):', "if True:", UNNAMED),
    ("a bound may replace a value the request states", C,
     "    if name in data:\n        raise", "    if False:\n        raise", CARRIED),
    ("low >= high is accepted", C, "\n            or not pair[0] < pair[1]):", "):", ORDER),
    ("a budget stop is not recorded and the runs go on", C,
     '            not_run = budget.stops()[-1]["reason"]\n            return\n', "            return\n", BUDGET),
    ("a stopped run still reports exhaustive coverage", C,
     '"exhaustive": exhaustive and not_run is None,', '"exhaustive": exhaustive,', BUDGET),
    ("whole-number bounds make the input a whole number (#402 before this fix)", C,
     "    integer = whole_only\n", "    integer = isinstance(low, int) and isinstance(high, int)\n", WHOLE_BOUNDS),
    ("the method's refusal of a fraction is not read", C,
     'if step == "domain" and _whole_only(out, name):', "if False:", WRITTEN),
    ("a diagnostic counts as a change of answer", C,
     'aside = DIAGNOSTIC_OUTPUTS.get(p["method"], ())', "aside = ()", DIAGNOSTIC),
    ("the diagnostics' movement is not said", C,
     '(f" ({varies})" if varies else "")', '""', DIAGNOSTIC),
    ("a range that answers nowhere reads as one answer", C,
     '    elif not any(points[v]["state"] in ANSWER_STATES for v in done):', "    elif False:", NO_ANSWER),
]


def purge(repo: Path):
    for cache in repo.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def pytest(repo: Path, node: str):
    purge(repo)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                          cwd=repo, env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600)


def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-bounded-unknown-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        baseline = pytest(repo, TESTS)
        if baseline.returncode != 0:
            print("BASELINE_FAILS", baseline.stdout[-2000:])
            return 1
        print("BASELINE_PASSES")
        for name, relative, old, new, node in MUTANTS:
            path = repo / relative
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name); invalid += 1; continue
            path.write_text(original.replace(old, new))
            try:
                run = pytest(repo, node)
            finally:
                path.write_text(original)
            caught = (run.returncode == 1 and f"FAILED {node.split('::')[0]}::" in run.stdout
                      and "ERROR collecting" not in run.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
