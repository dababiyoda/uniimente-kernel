"""Directive ask S33.A1 (unit MU-C): each rule that keeps the body's credential vault out of a worker must fail a
behavioural test when removed.

    python scripts/ci/check_vault_absent_mutants.py

Every mutant opens one way from a worker to the body's real ``secrets.json``. The tests in
tests/unit/test_greg_vault_absent_from_workers.py run real workers (bubblewrap, and the Landlock floor under
``supervised``) next to a real vault. Mutants are applied to greg/worker_isolation.py, greg/isolation.py and
greg/workers.py in a scratch copy of the repository, never to the working tree. A mutant is caught only when the test
file reports a FAILED test. The envelope tests skip on a host without bubblewrap, so there their mutants survive and
the gate fails rather than pass. Exit status 1 if any mutant survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ENVELOPE = "greg/worker_isolation.py"
FLOOR = "greg/isolation.py"
WORKERS = "greg/workers.py"
TESTS = "tests/unit/test_greg_vault_absent_from_workers.py"
MUTANTS = [
    (ENVELOPE, "the envelope shows the workspace's ancestors (the body home)",
     '        argv += ["--tmpfs", str(cwd.parent),',
     '        argv += ["--ro-bind", str(cwd.parents[2]), str(cwd.parents[2]), "--tmpfs", str(cwd.parent),'),
    (ENVELOPE, "the envelope shows the host's /tmp over its private one",
     '        argv += ["--bind", str(runtime / "tmp"), "/tmp"]',
     '        argv += ["--ro-bind", "/tmp", "/tmp"]'),
    (FLOOR, "the Landlock floor grants a read of the body home",
     "    for name in WORKER_DEVICES:",
     "    grants[workdir.parents[2]] = READ_FILE | READ_DIR\n    for name in WORKER_DEVICES:"),
    (WORKERS, "the supervised fallback runs without its Landlock floor",
     '    if not envelope.get("landlock_floor"):', '    if True:'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="vault-absent-mutants-"))
