"""Directive ask S47.A4, "shuts down safely when GREG's runtime cannot start": each rule by which a STOP holds then must
fail a behavioural test when removed.

    python scripts/ci/check_unstartable_stop_mutants.py

Mutants are applied to greg/cli.py and greg/__main__.py in a scratch copy of the repository, never to the working tree. Exit status 1 if
any mutant survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

CLI, MAIN = "greg/cli.py", "greg/__main__.py"
TESTS = "tests/integration/test_greg_stop_unstartable_process.py"
MUTANTS = [
    (CLI, "a body that cannot start ignores its STOP and is started again for ever",
     "                if not stopped:\n                    raise", "                raise"),
    (CLI, "a body that cannot start exits clean without any STOP",
     "                if not stopped:\n                    raise\n", ""),
    (CLI, "the error of a running body is hidden by a STOP that arrived meanwhile",
     "                if not stopped:\n", "                if not Layout(home).stop_file.exists():\n"),
    (CLI, "a stopped body ends so soon that supervisord starts it again",
     "time.sleep(max(0.0, service.START_SECONDS + 0.5 - (time.monotonic() - began)))", "pass"),
    (MAIN, "a broken dependency keeps a stopped body restarting",
     "    if not _stopped_run(sys.argv[1:]):\n        raise", "    raise"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="unstartable-stop-mutants-"))
