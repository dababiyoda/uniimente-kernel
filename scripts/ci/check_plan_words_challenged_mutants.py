"""Mind item 3, "challenge its best answer" and "notice what it overlooked" (2026-11-22), for a plan in words.

``plan_in_words(challenge=True)`` adds a read-only second look at the same plan through the cognition compile, which
moves a few numbers, one at a time, to find what the decision hinges on and audits the plan against its stakes. Each mutant removes one
part of that in a scratch copy of the tree; the named test must then fail. Bytecode is never written and every
__pycache__ is purged before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_plan_words_challenged.py"
LIVE = f"{TESTS}::test_a_words_plan_is_certified_challenged_and_audited_on_one_mission"
TYPED = f"{TESTS}::test_a_plan_without_numbers_from_the_world_is_still_challenged"
RULES = f"{TESTS}::test_a_challenge_needs_each_quantitys_range_and_known_stakes"
SAME = f"{TESTS}::test_without_challenge_the_mission_is_unchanged"
T = "greg/templates.py"
MUTANTS = [
    ("the challenge is never added to the mission", T,
     '        spec["success_checks"].append({\n            "check_id": "challenged"',
     '        (lambda *_: None)({\n            "check_id": "challenged"', LIVE),
    ("live inputs are not treated as stochastic", T,
     '**({"deterministic_or_stochastic": "stochastic"} if declared else',
     '**({"deterministic_or_stochastic": "deterministic"} if declared else', LIVE),
    ("the founder's typed numbers are treated as certain", T,
     '                        "uncertainty_structure": "the founder\'s stated numbers are estimates"})}',
     '                        })}', TYPED),
    ("a lower-stakes plan is accepted though the compile will not challenge it", T,
     "        if stakes not in PLAN_CHALLENGED_STAKES:\n", "        if False:\n", RULES),
    ("a quantity without a range is accepted", T, "    if unbounded:\n", "    if False:\n", RULES),
    ("a challenge that re-ran nothing still closes the mission", T,
     '"predicate": {"op": "gte", "field": "sensitivity.answered", "value": 1}})',
     '"predicate": {"op": "exists", "field": "sensitivity.decision_hinges_on"}})',
     f"{TESTS}::test_a_challenge_that_re_ran_nothing_does_not_close_the_mission"),
    ("a challenged plan shares the plain plan's mission id", T,
     "+ ([stakes] if challenge else [])", "+ []", SAME),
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
    with tempfile.TemporaryDirectory(prefix="greg-plan-words-challenged-mutants-") as temp:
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
