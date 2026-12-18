"""GREG challenges its best answer one number at a time (Mind item 3, 2026-11-22).

Each mutant removes one part of the change in a scratch copy of the tree; a behavioral test must then fail. Bytecode
is never written and every __pycache__ is purged before each run, so no mutant is judged against a stale module.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_challenge_leaves.py"
NAMES = f"{TESTS}::test_the_challenge_names_the_capacity_the_cut_rests_on"
VALUE = f"{TESTS}::test_a_number_that_moves_only_the_value_is_not_called_a_decision_change"
FIRST = f"{TESTS}::test_numbers_in_the_answer_are_challenged_first_and_the_rest_are_untested_not_robust"
LEAF = f"{TESTS}::test_one_leaf_moves_and_no_other"
SKEL = f"{TESTS}::test_the_skeleton_keeps_what_was_decided_and_blanks_how_much"
ZERO = f"{TESTS}::test_a_quantity_that_drops_to_zero_is_a_changed_decision_not_a_changed_value"
C = "greg/cognition/compiler.py"
MUTANTS = [
    ("the whole input is scaled again (the behaviour before this change)", C,
     "        varied = _with_leaf(data, path, moved_to)\n",
     "        varied = {**data, path.split('[')[0].split('.')[0]: _scaled(data[path.split('[')[0].split('.')[0]], 1.1)}\n",
     NAMES),
    ("every leaf at the path's depth moves, not the one named", C,
     "        return new if prefix == path else value\n", "        return new\n", LEAF),
    ("a changed number counts as a changed decision", C,
     "        return abs(value) > 1e-9\n", "        return value\n", VALUE),
    ("a quantity that drops to zero is not a changed decision", C,
     "        return abs(value) > 1e-9\n", "        return None\n", ZERO),
    ("numbers in the answer are not challenged first", C,
     "    order = sorted(leaves, key=lambda leaf: float(leaf[1]) not in in_answer)\n",
     "    order = list(reversed(leaves))\n", FIRST),
    ("a leaf beyond the operator's runs is challenged anyway", C,
     "        if n >= SENSITIVITY_RUNS:\n", "        if False:\n", FIRST),
    ("the hinge is not named in the dissent", C,
     '        receipt["dissent"].append(f"challenge: the decision changes when {\', \'.join(hinges)} alone moves by 10%")\n',
     "        pass\n", NAMES),
    ("the skeleton blanks the decision too", C,
     "        return {k: _skeleton(v) for k, v in value.items()}\n    return [_skeleton(v) for v in value]\n",
     "        return None\n    return None\n", SKEL),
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
    with tempfile.TemporaryDirectory(prefix="greg-challenge-leaves-mutants-") as temp:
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
