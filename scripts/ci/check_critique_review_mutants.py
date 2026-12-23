"""Each way of faking a repaired critique or a founder's review must fail its test.

Directive S30.A2 (a critique closes only fail-before, pass-after) and S30.A3 (a signed review). Every mutant runs in a scratch copy with bytecode off, against the unit test file that
guards it. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
C, I, T = "tests/unit/test_greg_critique_regression.py", "greg/improvement.py", "greg/tribunal.py"
MUTANTS = [
    ("a pass alone closes a regression that never failed", C, I,
     '            elif state == "OPEN" and failed:\n', '            elif state == "OPEN":\n'),
    ("a pass from before the critique closes it", C, I,
     '            elif at[e.event_id] < at[critique_event]:\n', '            elif False:\n'),
    ("a critique of later work inherits a failure already fixed", C, I,
     'if failed and failed["event_id"] != critique["target_event_id"]:', 'if False:'),
    ("a check that fails again leaves the regression closed", C, I,
     '                    transitions.append(("reopened", failed, passed))\n', ''),
    ("an unreadable sensor counts as the failure", C, I,
     'condition["check_id"]) or not _measured(o):', 'condition["check_id"]):'),
    ("a finished mission's check is accepted", C, I,
     '    if mission.status in TERMINAL:\n', '    if False:\n'),
    ("a named check with no regression description is accepted", C, T,
     '        if epistemic or not body.get("regression"):\n', '        if False:\n'),
    ("the body never settles a named check", C, "greg/body.py",
     '        improvement.settle_check_regressions(self.journal)', '        pass'),
    ("a review of another ledger is accepted", C, T,
     '    if journal.event_hash(through) != body["through_event_hash"]:\n', '    if False:\n'),
    ("a review moves the window back", C, T,
     'and order[through] <= order[last[-1]]:', 'and False:'),
    ("a review swallows what was recorded after the report was read", C, T,
     '    record = {"through_event": through, "through_event_hash"',
     '    record = {"through_event": journal.replay()[-1].event_id, "through_event_hash"'),
    ("a device may sign the review", C, "greg/founder.py",
     'DEVICE_KINDS = ("DECISION", ', 'DEVICE_KINDS = ("TRIBUNAL_REVIEWED", "DECISION", '),
    ("what arrived after the report is marked as read", C, T,
     '{"through_event": report["window"]["through_event"],', '{"through_event": journal.replay()[-1].event_id,'),
    ("a refused exclusion still leaves its critique", C, T,
     '    if body.get("exclude_strategy") and not target.payload.get("mission_id"):', '    if False:'),
    ("a check no reading can pass counts as a demonstration", C, I,
     '    if predicate["op"] in ("gte", "lte", "count_gte") and', '    if False and'),
]


WORKERS = min(4, os.cpu_count() or 1)


def _copy(temp: str, n: int) -> Path:
    repo = Path(temp) / f"repo{n}"
    shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", ".pytest_cache"))
    return repo


def _pytest(repo: Path, *tests):
    env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests],
                          cwd=repo, env=env, capture_output=True, text=True, timeout=600)


def _judge(repo: Path, mutant) -> str:
    _, test, rel, old, new = mutant
    path = repo / rel
    original = path.read_text()
    if original.count(old) != 1:
        return "STALE"
    path.write_text(original.replace(old, new))
    try:
        done = _pytest(repo, test)
    finally:
        path.write_text(original)
    caught = done.returncode == 1 and "FAILED tests/unit/" in done.stdout and "ERROR collecting" not in done.stdout
    return "CAUGHT" if caught else "SURVIVED_OR_INVALID"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="greg-critique-review-mutants-") as temp:
        repos = [_copy(temp, n) for n in range(WORKERS)]
        base = _pytest(repos[0], C)
        if base.returncode != 0:
            print("UNMUTATED FAIL\n" + base.stdout[-2000:])
            return 1
        print("UNMUTATED PASS")
        # one worker per scratch copy, so no two mutants ever share a tree
        with ThreadPoolExecutor(WORKERS) as pool:
            shares = pool.map(lambda n: [(m[0], _judge(repos[n], m)) for m in MUTANTS[n::WORKERS]], range(WORKERS))
            verdicts = [row for share in shares for row in share]
    for name, verdict in verdicts:
        print(verdict, name)
    caught = sum(v == "CAUGHT" for _, v in verdicts)
    print(f"{caught}/{len(MUTANTS)} mutants caught")
    return int(caught != len(MUTANTS))


if __name__ == "__main__":
    raise SystemExit(main())
