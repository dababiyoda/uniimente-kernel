"""Directive ask S47.A4, "shuts down safely when GREG's runtime cannot start": each rule by which a STOP holds then must
fail a behavioural test when removed.

    python scripts/ci/check_unstartable_stop_mutants.py

Mutants are applied to greg/cli.py in a scratch copy of the repository, never to the working tree. Exit status 1 if
any mutant survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

CLI = "greg/cli.py"
TESTS = "tests/integration/test_greg_stop_unstartable_process.py"
MUTANTS = [
    (CLI, "a body whose runtime cannot start ignores its STOP and is restarted for ever",
     "not Layout(home).stop_file.exists():\n                    raise", "True:\n                    raise"),
    (CLI, "a body that cannot start exits clean without any STOP",
     "(body is not None and body.ledger is not None) or not Layout(home).stop_file.exists():",
     "body is not None and body.ledger is not None:"),
    (CLI, "an error after the ledger opened is hidden by a STOP",
     "if (body is not None and body.ledger is not None) or not", "if not"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="unstartable-stop-mutants-"))
