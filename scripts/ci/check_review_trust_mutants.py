"""Each way of faking a repaired critique, a founder's review or a trusted venture must fail its test.

Directive S30.A2 (a critique closes only fail-before, pass-after), S30.A3 (a signed review) and S44.A2 (the trust floor
under a compounding claim). Every mutant runs in a scratch copy with bytecode off, against the unit test file that
guards it. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
C, V = "tests/unit/test_greg_critique_regression.py", "tests/unit/test_greg_venture_trust_floor.py"
I, T, B = "greg/improvement.py", "greg/tribunal.py", "greg/venture_books.py"
MUTANTS = [
    ("a pass alone closes a regression that never failed", C, I,
     'elif state == "OPEN" and failed and at[', 'elif state == "OPEN" and at['),
    ("a pass from before the critique closes it", C, I,
     ' and at[e.event_id] > at[critique_event]:', ':'),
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
    ("a rejected case leaves the compounding claim standing", V, B,
     'and quality and not distrusted\n', 'and quality\n'),
    ("a breach in the teaching venture is not read", V, B,
     'sorted({source, target} & set(broken))', 'sorted({target} & set(broken))'),
    ("a surplus below the trust floor is reinvestable", V, B,
     ' and not row.get("trust_breaches")\n', '\n'),
    ("a refuted appraisal does not break the floor", V, B,
     '        if e.payload["verdict"] == "REFUTED":\n', '        if False:\n'),
    ("an appraisal that reached no verdict repairs the floor", V, B,
     ' and e.payload.get("verdict") in ("VERIFIED", "REFUTED")}', '}'),
    ("a delivery that no longer replicates is still trusted", V, B,
     '        if mid in why:\n', '        if False:\n'),
    ("a source that merely moved on breaks the floor", V, "greg/corrections.py",
     '            if c["class"] == cause and cid not in requalified}', '            if cid not in requalified}'),
]


def main() -> int:
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-review-trust-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}

        def run(*tests):
            return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests],
                                  cwd=repo, env=env, capture_output=True, text=True, timeout=600)
        base = run(C, V)
        if base.returncode != 0:
            print("UNMUTATED FAIL\n" + base.stdout[-2000:])
            return 1
        print("UNMUTATED PASS")
        for name, test, rel, old, new in MUTANTS:
            path = repo / rel
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name)
                invalid += 1
                continue
            path.write_text(original.replace(old, new))
            try:
                done = run(test)
            finally:
                path.write_text(original)
            caught = done.returncode == 1 and "FAILED tests/unit/" in done.stdout and "ERROR collecting" not in done.stdout
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} mutants caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
