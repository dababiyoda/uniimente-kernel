"""Mind item 3, "turn a plain-English goal into a plan" (2026-11-22): a limit in the words may name a declared input.

``day + night <= agents.`` binds to a sensing step's answer and ``day at most site.`` to a collective's choice through
the founder's table, on the same signed words mission. Each mutant removes one part of that in a scratch copy of the
tree; the named test must then fail. Bytecode is never written and every __pycache__ is purged before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_plan_words_reads_inputs.py"
PLAN = f"{TESTS}::test_one_words_mission_senses_votes_acquires_and_plans"
WORDS = f"{TESTS}::test_the_words_name_only_declared_inputs"
BAD = f"{TESTS}::test_a_malformed_input_is_refused_before_signing"
T = "greg/templates.py"
MUTANTS = [
    ("an undeclared name binds as an input", T, "                elif rhs in inputs:\n", "                elif True:\n",
     WORDS),
    ("a quantity may also be an input", T,
     "    if clash := sorted(set(names) & set(inputs)):\n", "    if clash := []:\n", WORDS),
    ("the collective's raw choice reaches the plan instead of the founder's entry", T,
     '**({"$cases": declared[name]["cases"]} if "cases" in declared[name]', '**({} if "cases" in declared[name]', PLAN),
    ("the input's producing step is not added to the mission", T,
     '        spec["strategies"].insert(len(spec["strategies"]) - 1, {',
     '        (lambda *_: None)(len(spec["strategies"]) - 1, {', PLAN),
    ("any capability may produce an input", T,
     '        if not str(step.get("capability", "")).startswith("cognition.") \\\n',
     '        if False \\\n', BAD),
    ("an input no limit names is accepted", T,
     "    if unused := sorted(set(declared) - used):\n", "    if unused := []:\n", BAD),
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
    with tempfile.TemporaryDirectory(prefix="greg-plan-words-inputs-mutants-") as temp:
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
