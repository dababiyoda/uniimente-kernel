"""Directive asks S73.A1 and S73.A2: each rule that keeps the computed final report honest must fail a behavioural
test when removed.

The report answers directive section 73's forty items from evidence and marks what it cannot compute. Each mutant
below removes one rule that stops it inflating completeness; tests/unit/test_final_report.py must catch every one in
a copy of the repository without .git, where the tests that need git history skip.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TARGET = "acceptance/final_report.py"
TESTS = "tests/unit/test_final_report.py"
MUTANTS = [
    ("the report is called complete whatever its items' bases",
     '"report_complete": by_basis.get("COMPUTED", 0) == len(ITEMS),', '"report_complete": True,'),
    ("the prompt is called built whatever the directive report says",
     '"prompt_completely_built": s["prompt_completely_built"],\n', '"prompt_completely_built": True,\n'),
    ("a CI record of another commit is read as this commit's", "    if shas != {head}:", "    if False:"),
    ("a pending check leaves the run green", '"all_green": not failing and not pending}',
     '"all_green": not failing}'),
    ("a renumbered section still answers a status item", '        if s is None or s["heading"] != heading:',
     "        if s is None:"),
    ("one done section makes a subsystem done", 'overall = "DONE" if statuses == {"DONE"}',
     'overall = "DONE" if "DONE" in statuses'),
    ("an intent file that names no intent is dropped", "        if not named:\n            unreadable.append(rel)",
     "        if not named:\n            pass"),
    ("an errored test is left out of the negative evidence",
     'v.get("outcome") in ("failed", "error")', 'v.get("outcome") == "failed"'),
    ("a summary that calls an incomplete report complete passes the check",
     '    if s.get("report_complete") and computed != len(ITEMS):', "    if False:"),
    ("an uncomputed item may carry a value", '        if i.get("basis") != "COMPUTED" and i.get("value") is not None:',
     "        if False:"),
    ("a report missing an item passes the check",
     "    if [i.get(\"n\") for i in items] != list(range(1, len(ITEMS) + 1)):", "    if False:"),
]


def _pytest(repo: Path, *extra: str):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *extra, TESTS], cwd=repo,
                          env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=900)


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory(prefix="final-report-mutants-") as temp:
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
