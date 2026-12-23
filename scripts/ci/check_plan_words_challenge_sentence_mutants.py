"""Mind item 3, "challenge its best answer", and item 1, "Ask one precise question" (2026-11-22), for a plan the
founder writes in words.

A sentence in the controlled language, ``Challenge it as a financial plan.``, asks for the challenge #495 built and
names the stakes it is audited against; without stakes GREG asks which. Each mutant removes one part of that in a
scratch copy of the tree; the named test must then fail. Bytecode is never written and every __pycache__ is purged
before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_plan_words_challenge_sentence.py"
LIVE = f"{TESTS}::test_the_founders_words_ask_for_a_challenge_and_the_mission_runs_it"
SAME = f"{TESTS}::test_the_sentence_names_the_stakes_and_is_the_same_mission_as_the_argument"
ASK = f"{TESTS}::test_without_stakes_greg_asks_one_precise_question"
ONCE = f"{TESTS}::test_a_challenge_sentence_given_twice_or_with_the_argument_disagreeing_is_refused"
T = "greg/templates.py"
MUTANTS = [
    ("the founder's sentence is ignored", T, "        challenge, stakes = True, asked\n",
     "        pass\n", LIVE),
    ("the named stakes are dropped for the default", T, "        challenge, stakes = True, asked\n",
     "        challenge = True\n", SAME),
    ("a request without stakes defaults to financial", T, "    if asked[0] is None:\n",
     "    if asked[0] is None and False:\n", ASK),
    ("the sentence stays in the words the plan reads", T, "    params = read_plan_words(words,",
     "    params = read_plan_words(text,", LIVE),
    ("a decimal point ends a sentence", T, '(?<=[.!?;])\\s+|\\n+", text)', '(?<=[.!?;])\\s*|\\n+", text)',
     f"{TESTS}::test_a_decimal_is_not_the_end_of_a_sentence"),
    ("a second sentence silently wins", T, "    if len(asked) > 1:\n", "    if False:\n", ONCE),
    ("the words and the argument may disagree", T, "        if challenge and stakes != asked:\n",
     "        if False:\n", ONCE),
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
    with tempfile.TemporaryDirectory(prefix="greg-plan-words-challenge-sentence-mutants-") as temp:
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
