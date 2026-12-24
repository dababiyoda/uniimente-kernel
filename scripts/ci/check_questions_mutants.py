"""Each way of letting a question answer without evidence, or act, must fail the question tests (directive S27.A2).

Every mutant runs in a scratch copy of the repository, with bytecode off, so a stale compiled module can never
stand in for the mutated source. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = ["tests/unit/test_greg_questions.py", "tests/unit/test_ingress_plane_conformance.py"]
Q = "greg/questions.py"
MUTANTS = [
    ("a sentence that cites nothing is shown", Q,
     '            if not sentence["evidence"]:\n',
     '            if False:\n'),
    ("a cited id the ledger does not hold is shown", Q,
     '            missing = [i for i in sentence["evidence"] if i not in ids]\n',
     '            missing = []\n'),
    ("an unknown mission is answered as if it existed", Q,
     '    return (near[0] if len(near) == 1 else None), registered\n',
     '    return (near[0] if len(near) == 1 else token), registered\n'),
    ("an unrecognized question is guessed as a request for decisions", Q,
     '    return "unknown", {}\n\n\n# -- answering',
     '    return "needs", {}\n\n\n# -- answering'),
    ("a question is kept as intake on the body", Q,
     '    with observe(home, actor="spiffe://uniimente.internal/greg/question-reader") as journal:\n',
     '    from greg.body import drop_intake\n'
     '    drop_intake(home, source="founder://question", channel="question", content=str(question))\n'
     '    with observe(home, actor="spiffe://uniimente.internal/greg/question-reader") as journal:\n'),
    ("the spend window is ignored", Q,
     '        if not span.holds(e):\n            continue\n',
     ''),
    ("a model rewording may add facts", Q,
     '    if added:\n',
     '    if False:\n'),
    ("the phone's question is answered without a signed read", "greg/remote.py",
     '            try:\n                principal = reader.verifier.verify_read(headers, method=method, path=path, now=now)\n'
     '            except (FounderAuthError, ValueError) as exc:\n                raise RemoteError(401, str(exc))\n'
     '            out = questions.answer(',
     '            principal = "founder"\n            out = questions.answer('),
    ("the console shows the question unescaped", "greg/console.py",
     '"<p><a href=/>Back</a></p><section><h2>" + _e(out["question"]) + "</h2><table>"',
     '"<p><a href=/>Back</a></p><section><h2>" + out["question"] + "</h2><table>"'),
    ("the question channel records what it read", Q,
     '    if rephrase is not None and out["known"]:\n',
     '    journal.record("question.asked", {"q": str(question)[:200]})\n'
     '    if rephrase is not None and out["known"]:\n'),
]


def main() -> int:
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-question-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS]
        base = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=600)
        if base.returncode != 0:
            print("UNMUTATED FAIL\n" + base.stdout[-2000:])
            return 1
        print("UNMUTATED PASS")
        for name, rel, old, new in MUTANTS:
            path = repo / rel
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name)
                invalid += 1
                continue
            path.write_text(original.replace(old, new))
            try:
                run = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=600)
            finally:
                path.write_text(original)
            caught = run.returncode == 1 and "FAILED tests/unit/" in run.stdout and "ERROR collecting" not in run.stdout
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} mutants caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
