"""A supervised worker (no bubblewrap) is refused the host's local sockets and keeps the network; each rule fails its
test when removed. Needs Landlock and libseccomp.
Runner: mutation_harness.py."""
from mutation_harness import run

TESTS = "tests/unit/test_greg_landlock.py"
WORKERS = "greg/workers.py"
FLOOR = "greg/isolation.py"
MUTANTS = [
    (WORKERS, "a supervised worker keeps local sockets", "            no_host_sockets()\n", "            pass\n"),
    (WORKERS, "the record does not say when they stay open", '("denied" if no_host_sockets else', '("denied" if True else'),
    (FLOOR, "the network goes too", "_Compare(0, 7, 0xFFFFFFFF, 1)", "_Compare(0, 7, 0, 0)"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-supervised-sockets-mutants-"))
