"""Each rule a mutation gate is trusted for must fail a unit test when removed (directive section 69, S69.A6).

    python scripts/ci/check_gate_rules_mutants.py

Three groups, each run by the shared runner in a scratch copy of the repository, never in the working tree:

* what the shared runner counts as caught (scripts/ci/mutation_harness.py, tests/unit/test_mutation_harness.py):
  pytest exits 1, reports a FAILED test in the named file and reports no collection error; an anchor that does not
  occur exactly once is STALE; a stale or surviving mutant fails the gate; before any mutant every named test runs and
  none fails, or on a planted tree the planted test alone, named whole; each scratch copy has its own pytest base
  temporary directory and its own import path; an exception while judging one mutant loses no other verdict;
  MUTATION_WORKERS is used only as a whole number from 1 to the CPU count, a value not used being reported; and with
  more than one worker a catch counts only if it holds alone, after every parallel run has ended, in the copy the
  baseline ran in: the failing test passes by itself unmutated and fails with the mutant applied, the whole file
  standing in for a test that cannot pass by itself, and a copy whose tests no longer pass unmutated judges nothing;
* gate liveness (scripts/repo_review.py, tests/unit/test_repo_health_gates.py): a gate no workflow names reads as
  unwired, and an anchor that left its target reads as stale;
* the pin on KEPT_UNWIRED_GATES. The copy first receives a gate no workflow names, so the liveness test fails there
  until the mutant adds that gate to the kept list. With the mutant applied the only failing test is the pin, which
  is what this group shows: growing the list in the same change as a new unwired gate is refused.

Before any mutant, both test files must pass unmutated, read in place. The shared runner checks each group's tests
itself in its first scratch copy (BASELINE_FAILS), and for the planted group that the planted test is the only one
failing. This gate's own check runs first, on the working tree, so a failing file stops the gate before any copy of
the repository is made. (Until 2026-11-12 this said the check was kept because a mutant removes the runner's; the
mutants edit only the scratch copies' runner, never the one this gate imports, so that was not the reason.) A mutant
is caught only by a FAILED test. Exit status 1 if the baseline fails or any mutant survives or no longer applies.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
RUNNER = "scripts/ci/mutation_harness.py"
REVIEW = "scripts/repo_review.py"
RUNNER_TESTS = "tests/unit/test_mutation_harness.py"
LIVENESS_TESTS = "tests/unit/test_repo_health_gates.py"
PLANTED = "check_planted_mutants.py"
UNWIRED_TEST = "test_unwired_gates_match_the_shrink_only_list"   # what the planted gate makes fail, unmutated
CAUGHT_RULE = ('caught = (result.returncode == 1 and f"FAILED {tests}::" in result.stdout\n'
               '                      and "ERROR collecting" not in result.stdout)')
RUNNER_MUTANTS = [
    (RUNNER, "an empty list of mutants passes", "    if not mutants:\n", "    if False:\n"),
    (RUNNER, "any non-zero pytest exit counts as caught", CAUGHT_RULE, "caught = result.returncode != 0"),
    (RUNNER, "a failed test in a run that did not finish counts as caught",
     'result.returncode == 1 and f"FAILED', 'f"FAILED'),
    (RUNNER, "an error that is not a FAILED test counts as caught", ' and f"FAILED {tests}::" in result.stdout', ""),
    (RUNNER, "the word FAILED anywhere in the output counts as caught",
     'f"FAILED {tests}::" in result.stdout', '"FAILED " in result.stdout'),
    (RUNNER, "a failed test beside a collection error counts as caught",
     '\n                      and "ERROR collecting" not in result.stdout)', ")"),
    (RUNNER, "an anchor at several sites is applied", "if original.count(old) != 1:", "if original.count(old) == 0:"),
    (RUNNER, "a stale mutant does not fail the gate", 'print("STALE", name, flush=True)\n                    return False',
     'print("STALE", name, flush=True)\n                    return True'),
    (RUNNER, "a surviving mutant does not fail the gate", "invalid = verdicts.count(False)", "invalid = 0"),
    (RUNNER, "two mutants share one worker's scratch copy at once", "repo, env, command = free.pop()",
     "repo, env, command = free[0]"),
    (RUNNER, "a named test that already fails counts as a catch for every mutant",
     "if baseline.returncode != (0 if planted is None else 1) or failed != expected:", "if False:"),
    (RUNNER, "on a planted tree the planted failure itself counts as a catch",
     "caught = caught and planted not in failures(result.stdout)", "pass"),
    (RUNNER, "on a planted tree the baseline stops at the planted failure",
     'full = [part for part in command if part != "-x"]', "full = command"),
    (RUNNER, "on a planted tree only the first failing test is checked", "or failed != expected:",
     "or failed[:1] != expected:"),
    (RUNNER, "on a planted tree a test named with the planted name as its prefix counts as the planted one",
     "planted not in failures(result.stdout)", "planted not in result.stdout"),
    (RUNNER, "the summary is read from wherever its heading's words last appear, even inside a failure message",
     "SUMMARY_HEADING.fullmatch(line)", '"short test summary info" in line'),
    (RUNNER, "every copy runs pytest with one shared base temporary directory",
     "f\"--basetemp={Path(temp) / f'pytest{index}'}\"", "f\"--basetemp={Path(temp) / 'pytest'}\""),
    (RUNNER, "every copy imports from the first copy", '"PYTHONPATH": str(repo)',
     '"PYTHONPATH": str(Path(temp) / "repo0")'),
    (RUNNER, "an exception while judging one mutant loses the other verdicts", "except Exception as error:",
     "except ArithmeticError as error:"),
    (RUNNER, "a worker count in other digits, or above the CPU count, is used",
     're.fullmatch("[0-9]+", asked) and 1 <= int(asked) <= cpus', "asked.isdigit() and int(asked) >= 1"),
    (RUNNER, "a worker count that is not used is dropped without a word",
     "print(message, file=sys.stderr, flush=True)", "None"),
    (RUNNER, "a catch made beside other copies is counted without a lone run", "if caught and workers > 1:",
     "if caught and workers > 99:"),
    (RUNNER, "the lone run is made without the mutant applied",
     "path.write_text(original.replace(old, new))\n                return alone(argv)",
     "path.write_text(original)\n                return alone(argv)"),
    (RUNNER, "a catch the first failing test does not make alone is refuted without the whole file",
     'print("CAUGHT", name, flush=True)\n                        return True\n',
     'print("CAUGHT", name, flush=True)\n                        return True\n                    return False\n'),
    (RUNNER, "the whole file never decides a catch", "if catches(mutated(mutant, command)):", "if False:"),
    (RUNNER, "a copy whose tests fail unmutated after other mutants still judges a mutant",
     "if not passes_unmutated(None):", "if False:"),
    (RUNNER, "the lone run is made in a copy other than the baseline's",
     "repo, env, command = copies[0]                # the copy the baseline ran in",
     "repo, env, command = copies[-1]               # the copy the baseline ran in"),
]
LIVENESS_MUTANTS = [
    (REVIEW, "every gate reads as wired", "commands) is not None,", "commands) is not None or True,"),
    (REVIEW, "a comment that names a gate wires it", 're.split(r"(?:^|\\s)#", x)[0] for x', "x for x"),
    (REVIEW, "a workflow a person has to start wires a gate", "- MANUAL_TRIGGERS:", "- set():"),
    (REVIEW, "a step switched off wires a gate", "                if not _switched_off(step):", "                if True:"),
    (REVIEW, "a job switched off wires a gate", "[] if _switched_off(job) else job.get", "job.get"),
    (REVIEW, "any mention in a command wires a gate", "rf\"python3?\\b[^\\n;&|]*\\bscripts/ci/{re.escape(gate.name)}\\b\"",
     "re.escape(gate.name)"),
    (REVIEW, "a gate that lists no mutant reads as listing one",
     "max(_mutants_listed(gate), len(counts)),", "max(_mutants_listed(gate), len(counts), 1),"),
    (REVIEW, "a copy that leaves the cache out counts as purging it", "               and id(n) not in copied for n", "               for n"),
    (REVIEW, "a gate that writes no source is accused", "    if not any(name(c) in (\"write_text\", \"write_bytes\") for c in calls):\n        return True\n", ""),
    (REVIEW, "an unreadable gate counts as safe", "        return tree is not None\n", "        return True\n"),
    (REVIEW, "the shared runner's order is not read", "anchor = vals[2] if name_second", "anchor = vals[2] if False"),
    (REVIEW, "a named constant is not read", "        return names.get(node.id)\n", "        return None\n"),
    (REVIEW, "an anchor that left its target is not reported",
     'for t, a, c in counts if c == 0 or one and c > 1],', 'for t, a, c in counts if one and c > 1],'),
    (REVIEW, "an anchor at two sites passes in a gate that wants one",
     'for t, a, c in counts if c == 0 or one and c > 1],', 'for t, a, c in counts if c == 0],'),
    (REVIEW, "a gate's own exactly-one rule is not seen", '    return _uses_runner(tree) or any(\n        isinstance(n, ast.Compare)',
     '    return _uses_runner(tree) or any(\n        False and isinstance(n, ast.Compare)'),
    (REVIEW, "the shared runner's exactly-one rule is not seen", '    return _uses_runner(tree) or any(\n        isinstance(n, ast.Compare)',
     '    return any(\n        isinstance(n, ast.Compare)'),
    (REVIEW, "a definition copied by name is read as an anchor",
     '"append", "create", "copy_def", "copy_body",', '"append", "create",'),
]
GROWTH_MUTANTS = [
    (REVIEW, "a new unwired gate joins the kept list in the same change",
     "KEPT_UNWIRED_GATES = {\n", f'KEPT_UNWIRED_GATES = {{\n    "{PLANTED}": "planted",\n'),
]


def baseline() -> int:
    """Both test files pass on the unmutated tree, read in place (pytest writes nothing: no bytecode, no cache)."""
    clean = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", RUNNER_TESTS,
                            LIVENESS_TESTS], cwd=ROOT, capture_output=True, text=True, timeout=900)
    print("UNMUTATED", "PASS" if clean.returncode == 0 else "FAIL", flush=True)
    if clean.returncode:
        print(clean.stdout[-2000:], flush=True)
    return int(clean.returncode != 0)


def main() -> int:
    if baseline():
        return 1
    status = run(RUNNER_MUTANTS, RUNNER_TESTS, prefix="gate-rules-runner-", root=ROOT, purge_dirs=("scripts", "tests"))
    status |= run(LIVENESS_MUTANTS, LIVENESS_TESTS, prefix="gate-rules-liveness-", root=ROOT,
                  purge_dirs=("scripts", "tests"))
    with tempfile.TemporaryDirectory(prefix="gate-rules-planted-") as temp:
        planted = Path(temp) / "repo"
        shutil.copytree(ROOT, planted, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        (planted / "scripts" / "ci" / PLANTED).write_text(
            '"""Planted by check_gate_rules_mutants.py: a mutation gate no workflow runs."""\n'
            'MUTANTS = [("no-op", "scripts/repo_review.py", "def gate_liveness(", "def gate_liveness(", "")]\n')
        # The planted gate makes the liveness test fail before any mutant; the mutant is caught only when the pin
        # fails in its place. Until 2026-11-12 the runner took the planted failure itself for a catch.
        status |= run(GROWTH_MUTANTS, LIVENESS_TESTS, prefix="gate-rules-growth-", root=planted,
                      purge_dirs=("scripts", "tests"), failing_first=UNWIRED_TEST)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
