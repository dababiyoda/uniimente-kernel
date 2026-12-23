"""Directive ask S63.A2: each rule that places a venture on section 63's wedge ladder from the body ledger must fail
a behavioural test when removed.

The ladder is SERVICE -> PROCESS -> PROOF -> TRUST -> DEFAULT -> INFRASTRUCTURE; each rung is a ledger proxy, and the
two rungs no ledger record can show are never met. Each mutant below removes one rule; tests/unit/test_greg_wedge_ladder.py
must catch every one in a copy of the repository without .git.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TARGET = "greg/venture_books.py"
TESTS = "tests/unit/test_greg_wedge_ladder.py"
MUTANTS = [
    ("a rung above an unmet one is reached", '            if not rungs[name]["met"]:\n                break',
     '            if not rungs[name]["met"]:\n                continue'),
    ("one verified run is proof", 'len(p.get("verified_runs", [])) >= MIN_PROOF_RUNS', 'len(p.get("verified_runs", [])) >= 1'),
    ("a failed run from the procedure still proves it", ' and not p.get("quality_failures")]', "]"),
    ("a returning buyer must be spelled identically", '" ".join(str(name).split()).casefold()', "str(name)"),
    ("a test-key closure counts at the founder tier", '("STRUCTURAL_CANDIDATE" if structural else "FOUNDER_TIER")',
     '"FOUNDER_TIER"'),
    ("a trend is stated over too few cases", "    if len(cases) < MIN_TREND_CASES:", "    if len(cases) < 2:"),
    ("unchanged friction reads as falling", '"falling" if late < early', '"falling" if late <= early'),
    ("a procedure run's buyer is not read", '    for part in ("inputs", "slots"):', '    for part in ("inputs",):'),
    ("an unrecordable rung counts as met",
     'rungs.setdefault(name, {"met": False, "evidence": [], "recordable": False})',
     'rungs.setdefault(name, {"met": True, "evidence": [], "recordable": False})'),
]


def _pytest(repo: Path, *extra: str):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *extra, TESTS], cwd=repo,
                          env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=900)


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory(prefix="wedge-ladder-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        path = repo / TARGET
        original = path.read_text()
        base = _pytest(repo)
        if base.returncode != 0:
            print("BASELINE_RED: the tests fail unmutated; no mutant is judged")
            print(base.stdout[-2000:])
            return 1
        for name, old, new in MUTANTS:
            if original.count(old) != 1:
                print("STALE", name)
                bad += 1
                continue
            path.write_text(original.replace(old, new))
            run = _pytest(repo, "-x")
            caught = run.returncode == 1 and f"FAILED {TESTS}::" in run.stdout and "ERROR collecting" not in run.stdout
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            bad += not caught
            path.write_text(original)
    print(f"{len(MUTANTS)} mutants, {bad} survived or stale")
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
