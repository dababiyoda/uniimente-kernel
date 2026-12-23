"""Mind item 3, "turn a plain-English goal into a plan" and "Make those layers useful on the same mission", and item 1,
"Ask one precise question" (2026-11-22), for a plan whose words say where a limit's number comes from.

A measured input is tracked under the founder's own noise figure and a voted one passes the founder's own quorum;
what the words leave out is asked. Each mutant removes one part of that in a scratch copy of the tree; the named test
must then fail. Bytecode is never written and every __pycache__ is purged before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_plan_words_declare_inputs.py"
ASKED = f"{TESTS}::test_what_the_words_leave_out_is_asked_never_assumed"
SAME = f"{TESTS}::test_the_words_say_the_same_as_the_declared_inputs_and_can_be_challenged"
ITEM = f"{TESTS}::test_a_handoff_reads_a_list_item_by_index_and_nothing_past_the_end"
ROUTE = f"{TESTS}::test_the_proposal_says_what_the_numbers_are"
T, P = "greg/templates.py", "greg/planner.py"
MUTANTS = [
    ("a missing noise figure is assumed", T, '    if m["noise"] is None:\n        raise',
     '    if m["noise"] is None and False:\n        raise', ASKED),
    ("noise is taken as a variance", T, '"r": noise ** 2', '"r": noise', SAME),
    ("too few readings are accepted", T, "    if not low <= len(readings) <= high:\n", "    if False:\n", ASKED),
    ("a voter without a source counts as independent", T, '            if voter["source"] is None:\n',
     '            if False:\n', ASKED),
    ("one source may vote twice", T, '        if repeated := sorted({v for v in seen if seen.count(v) > 1}):\n',
     '        if repeated := []:\n', ASKED),
    ("a missing quorum rule is assumed", T, "    if quorum is None:\n",
     '    quorum = quorum or {"voters": "3", "share": "70"}\n    if quorum is None:\n', ASKED),
    ("a voted choice without a meaning is accepted", T, "    if missing := [c for c in choices if c not in cases]:\n",
     "    if missing := []:\n", ASKED),
    ("an input may be declared twice", T,
     "        if m[\"name\"] in found[kind] or (kind in", "        if False and (kind in", ASKED),
    ("a rule for an input nobody voted on is dropped", T,
     '    if orphans := sorted((set(found["needs"]) | set(found["means"])) - set(found["voted"])):\n',
     "    if orphans := []:\n", ASKED),
    ("the planner does not route a plan whose only numbers are measured", P,
     "(PLAN_LIMIT.search(text) or PLAN_INPUT.search(text))", "PLAN_LIMIT.search(text)", ROUTE),
    ("a list index past the end is not refused", "greg/pipeline.py", " and int(part) < len(output):", ":", ITEM),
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
    with tempfile.TemporaryDirectory(prefix="greg-plan-words-declare-inputs-mutants-") as temp:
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
