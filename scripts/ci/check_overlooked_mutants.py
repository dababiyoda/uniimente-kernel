"""GREG notices what its answer overlooked: the compile audits its own plan's requirements (Mind item 3, 2026-11-22).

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
TESTS = "tests/unit/test_greg_overlooked.py"
NAMED = f"{TESTS}::test_a_missing_tail_bound_and_missing_world_evidence_are_named_as_overlooked"
MET = f"{TESTS}::test_what_the_answer_did_deliver_is_met_and_authority_stays_with_the_gate"
NOHINGE = f"{TESTS}::test_an_inversion_with_no_hinge_is_overlooked_not_assumed"
UNCHECKED = f"{TESTS}::test_a_requirement_no_rule_reads_is_unchecked_never_met"
TAIL = f"{TESTS}::test_a_reported_worst_case_meets_the_tail_bound"
ABSTAIN = f"{TESTS}::test_an_abstention_audits_nothing"
C = "greg/cognition/compiler.py"
MUTANTS = [
    ("nothing is audited (the behaviour before this change)", C,
     '        receipt["requirements_audit"] = _audit_requirements(receipt) if result is not None else []\n',
     '        receipt["requirements_audit"] = []\n', NAMED),
    ("an abstention is audited as if it answered", C,
     "_audit_requirements(receipt) if result is not None else []", "_audit_requirements(receipt)", ABSTAIN),
    ("an unmet requirement is not named in the dissent", C,
     '        if receipt["overlooked"]:\n', '        if False:\n', NAMED),
    ("a missing tail bound is called met", C,
     "            ok = any(_TAIL.search(k) for k in _keys(result))\n", "            ok = True\n", NAMED),
    ("a reported worst case is not recognised", C,
     "            ok = any(_TAIL.search(k) for k in _keys(result))\n", "            ok = False\n", TAIL),
    ("an inversion with no hinge is called met", C,
     "            hinges = sens.get(\"decision_hinges_on\") or []\n", "            hinges = ['assumed']\n", NOHINGE),
    ("authority is checked by the compile instead of deferred", C,
     '            row = ("deferred", "decided by the Kernel Gate or the founder, never by the compile", "authority_state")\n',
     '            row = ("met", "assumed", "authority_state")\n', MET),
    ("a requirement no rule reads is called met", C,
     '            row = ("unchecked", "no rule reads this requirement", None)\n',
     '            row = ("met", "assumed", None)\n', UNCHECKED),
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
    with tempfile.TemporaryDirectory(prefix="greg-overlooked-mutants-") as temp:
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
