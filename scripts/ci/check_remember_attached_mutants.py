"""Mind item 3, "Remember what worked, what failed, and what should change the next decision" (2026-11-22).

A formed engine's conditional (WORLD_UNVERIFIED) answer is offered for realization, settles as that engine's outcome
only once the world has reported, and stays unscored on its certificate alone. Each mutant removes one part of that in
a scratch copy of the tree; the named test must then fail. Bytecode is never written and every __pycache__ is purged
before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_mind_remembers_attached_answer.py"
OFFERED = f"{TESTS}::test_the_attached_engines_conditional_answer_is_offered_for_realization_and_unscored_until_then"
KEPT = f"{TESTS}::test_a_kept_promise_is_remembered_as_what_worked"
DISPUTE = f"{TESTS}::test_conflicting_reports_score_nothing_until_a_signed_resolution_accepts_one"
S = "greg/cognition/settlement.py"
MUTANTS = [
    ("a conditional answer is scored on its certificate alone", S,
     '        if (observations.get(identity, {}).get("world") or {}).get("state") not in WORLD_DECIDED:\n',
     "        if False:\n", OFFERED),
    ("a formed conditional answer is not marked conditional", S,
     '                if outcome.get("conditional"):\n                    conditional.add(identity)\n', "", OFFERED),
    ("formed answers are not offered for realization", S,
     "claims = _construction_claims(journal, constructed, functions, formed) if constructed or formed else {}",
     "claims = _construction_claims(journal, constructed, functions, formed) if constructed else {}", OFFERED),
    ("a formed answer promises nothing", S,
     "    if built.get(\"selection_level\") == FORMED_SELECTION:\n        return _formed_promise(built)\n", "", OFFERED),
    ("a realization refuses a formed answer", S,
     "        built = _objective_answer(retained, _constructed_versions(journal), _formed_versions(journal))\n",
     "        built = _constructed(retained, _constructed_versions(journal))\n", KEPT),
    ("a reported world outcome does not decide a conditional answer", S,
     'WORLD_DECIDED = ("reported", "verdict_concordant", "adjudicated", "disputed")',
     'WORLD_DECIDED = ("verdict_concordant", "adjudicated", "disputed")', KEPT),
    ("a resolution refuses a formed answer", S,
     "    built = _objective_answer(retained, constructed, formed)\n    if built is None:\n        raise ValueError(\"resolutions",
     "    built = _constructed(retained, constructed)\n    if built is None:\n        raise ValueError(\"resolutions", DISPUTE),
    ("a formed answer's observations are in no claim", S,
     ("_construction_claims(journal, constructed, _constructed_functions(journal),\n"
      "                                                        formed)"),
     "_construction_claims(journal, constructed, _constructed_functions(journal))", DISPUTE),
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
    with tempfile.TemporaryDirectory(prefix="greg-remember-attached-mutants-") as temp:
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
