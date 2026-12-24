"""Each rule that ends everything a worker started fails its test when removed. Runner: mutation_harness.py."""
from mutation_harness import run

TESTS = "tests/integration/test_greg_worker_tree.py"
WORKERS = "greg/workers.py"
ENVELOPE = "greg/worker_isolation.py"
MUTANTS = [
    (WORKERS, 'no keeper',
     'preexec_fn=_keep(os.getpid(), preexec_fn) if kept else preexec_fn',
     'preexec_fn=preexec_fn'),
    (WORKERS, 'the keeper does not adopt orphans',
     'held = libc.prctl(36, 1, 0, 0, 0) == 0 ',
     'held = True '),
    (WORKERS, 'a keeper outlives a killed body',
     'while status is None and os.getppid() == body:',
     'while status is None:'),
    (WORKERS, 'the keeper leaves what the worker left',
     '        left = _descendants(me, _proc_table())\n',
     '        left = set()\n'),
    (WORKERS, "the worker's exit code is lost",
     'os._exit(os.WEXITSTATUS(status) if status is not None else 125)',
     'os._exit(0)'),
    (WORKERS, "the worker's signal is lost",
     'if status is not None and os.WIFSIGNALED(status):',
     'if False:'),
    (WORKERS, 'the worker runs unconfined',
     '            if preexec_fn is not None:\n                preexec_fn()\n            return\n',
     '            return\n'),
    (WORKERS, 'the last resort kills only the group',
     '        kill_worker_tree(group, None, rounds=5)      # what left the group is still under its keeper (_keep)\n',
     ''),
    (WORKERS, 'the keeper dies before it has reaped the worker',
     'kept = root in _KEEPERS\n',
     'kept = False\n'),
    (WORKERS, 'the envelope is not told that the keeper is the parent',
     '            preexec_fn.parent = os.getpid()  ',
     '            pass  '),
    (ENVELOPE, 'an enveloped worker runs although its parent died first',
     'if os.getppid() != preexec.parent:',
     'if False:'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-worker-tree-mutants-"))
