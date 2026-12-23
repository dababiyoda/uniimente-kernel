"""Directive ask S65.A1: each rule of the deliberation audit must fail a behavioural test when removed.

tools/deliberation_audit.py sees what the founder's vendored two-pass validator cannot: a material decision with no
record, and consensus manufactured by silence, copying or erased concerns. Each mutant below removes one rule;
tests/unit/test_deliberation_records.py must catch every one in a copy of the repository without .git.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TARGET = "tools/deliberation_audit.py"
TESTS = "tests/unit/test_deliberation_records.py"

MUTANTS = [
    ("a decision the founder must rule on hides real dissent too", "    if decision != FORWARDED:",
     "    if False:"),
    ("a recorded dissent entry no longer answers an overruled role",
     "            if recommendation and recommendation != decision and _norm(role.get(\"role\")) not in dissenting:",
     "            if recommendation and recommendation != decision:"),
    ("a dissent entry must spell the role's name exactly",
     "    dissenting = {_norm(entry.get(\"role\")) for entry",
     "    dissenting = {entry.get(\"role\") for entry"),
    ("copied positions are not looked for", "        if position in first:", "        if False:"),
    ("a copied position is missed when its case or spacing differs",
     "        position = _norm(role.get(\"position\"))", "        position = role.get(\"position\")"),
    ("roles that name no concern beside a severe downside pass",
     "    if severe and roles and not any(role.get(\"material_concerns\") for role in roles):",
     "    if False:"),
    ("a decision that cites nothing passes", "        if not refs:\n            missing[rel] = \"cites no deliberation record\"",
     "        if False:\n            missing[rel] = \"cites no deliberation record\""),
    ("a decision whose cited record is absent passes",
     "        elif not any(path in records for ref in refs for path in _resolve(ref, adr, root)):",
     "        elif False:"),
    ("any existing file counts as a record",
     "        elif not any(path in records for ref in refs for path in _resolve(ref, adr, root)):",
     "        elif not any((root / path).exists() for ref in refs for path in _resolve(ref, adr, root)):"),
    ("a reference relative to the ADR is not followed",
     "    for candidate in (adr.parent / ref, root / ref.lstrip(\"/\")):",
     "    for candidate in (root / ref.lstrip(\"/\"),):"),
    ("a bare record name is not looked up", "    if \"/\" not in ref:", "    if False:"),
]


def _pytest(repo: Path, *extra: str):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *extra, TESTS], cwd=repo,
                          env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600)


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory(prefix="deliberation-audit-mutants-") as temp:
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
