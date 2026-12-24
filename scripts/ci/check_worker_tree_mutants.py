"""Each rule that ends everything a worker started fails its test when removed. Runner: mutation_harness.py."""
from mutation_harness import run

TESTS = "tests/integration/test_greg_worker_tree.py"
WORKERS = "greg/workers.py"
ENVELOPE = "greg/worker_isolation.py"
MUTANTS = [
    (WORKERS, 'no keeper',
     '        kept, keeper_spec = (_keeper_spec_for(body_pid, preexec_fn)\n                             if sys.platform.startswith("linux") else (False, None))',
     '        kept, keeper_spec = (False, None)'),
    (WORKERS, 'the keeper does not adopt orphans',
     'held = libc.prctl(36, 1, 0, 0, 0) == 0 ',
     'held = True '),
    (WORKERS, 'a keeper outlives a killed body',
     'while status is None and not term_seen and os.getppid() == body:',
     'while status is None and not term_seen:'),
    (WORKERS, 'the keeper leaves what the worker left',
     'while True:\n    left = _descendants(me, _proc_table())\n',
     'while True:\n    left = set()\n'),
    (WORKERS, "the worker's exit code is lost",
     '    os.kill(me, os.WTERMSIG(status))\nos._exit(os.WEXITSTATUS(status) if status is not None else 125)',
     '    os.kill(me, os.WTERMSIG(status))\nos._exit(0)'),
    (WORKERS, "the worker's signal is lost",
     '    os.kill(me, signal.SIGTERM)\nif status is not None and os.WIFSIGNALED(status):',
     '    os.kill(me, signal.SIGTERM)\nif False:'),
    (WORKERS, 'the worker runs unconfined',
     '        preexec_fn=worker_preexec, close_fds=True, pass_fds=pass_fds,',
     '        preexec_fn=None, close_fds=True, pass_fds=pass_fds,'),
    (WORKERS, 'the last resort kills only the group',
     '        kill_worker_tree(group, None, rounds=5)      # what left the group is still under its keeper (_keep)\n',
     ''),
    (WORKERS, 'the keeper dies before it has reaped the worker',
     'kept = root in _KEEPERS\n',
     'kept = False\n'),
    (WORKERS, 'the envelope is not told that the keeper is the parent',
     '        parent_pid = spec.get("override_parent", os.getpid())',
     '        parent_pid = body'),
    (ENVELOPE, 'an enveloped worker runs although its parent died first',
     'if os.getppid() != preexec.parent:',
     'if False:'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-worker-tree-mutants-"))
