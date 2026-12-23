"""Mind item 3, "Make those layers useful on the same mission" (2026-11-22): a collective's choice sets a plan number.

A ``$cases`` table beside ``$from_action`` is the founder's signed statement of what each producer value means; the
producer picks an entry and never writes the value; a value the table does not name binds nothing; the table holds
plain values only and never sets a protected key. Each mutant removes one part of that in a scratch copy of the tree;
the named test must then fail. Bytecode is never written and every __pycache__ is purged before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_mind_collective_feeds_plan.py"
PLAN = f"{TESTS}::test_the_teams_choice_sets_the_plans_day_capacity_through_the_founders_table"
CASES = f"{TESTS}::test_cases_map_only_a_named_choice_to_the_founders_value"
MALFORMED = f"{TESTS}::test_a_malformed_case_table_is_refused"
PROTECTED = f"{TESTS}::test_cases_never_set_a_protected_key"
P = "greg/pipeline.py"
MUTANTS = [
    ("a case table is refused outright", P,
     'if protected or not set(value) <= {"$from_action", "$cases"}:',
     'if protected or set(value) != {"$from_action"}:', PLAN),
    ("the producer's raw value is handed on instead of the founder's entry", P,
     "                return copy.deepcopy(cases[output])\n", "                return copy.deepcopy(output)\n", CASES),
    ("an unnamed value binds a default", P,
     "                if not isinstance(output, str) or output not in cases:\n",
     "                if False:\n", CASES),
    ("an empty table is accepted", P,
     "                if not isinstance(cases, dict) or not cases or len(cases) > 32 \\\n",
     "                if not isinstance(cases, dict) or len(cases) > 32 \\\n", MALFORMED),
    ("a table may nest another handoff", P,
     '                if "$from_action" in json.dumps(cases) or "$cases" in json.dumps(cases):\n',
     "                if False:\n", MALFORMED),
    ("a case table may set a protected key", P,
     'if protected or not set(value) <= {"$from_action", "$cases"}:',
     'if not set(value) <= {"$from_action", "$cases"}:', PROTECTED),
]


def purge(repo: Path):
    for cache in repo.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def pytest(repo: Path, node: str):
    purge(repo)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                          cwd=repo, env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600, check=False)


def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-collective-feeds-plan-mutants-") as temp:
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
