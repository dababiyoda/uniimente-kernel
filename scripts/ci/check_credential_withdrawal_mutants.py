"""Each rule that stops a withdrawn credential on a running body fails its test when removed.  Runner: mutation_harness.py."""
from mutation_harness import run

TESTS = "tests/unit/test_greg_credential_withdrawal.py"
MUTANTS = [
    ('greg/capabilities.py', 'a keyring key is never looked at again',
     'if _monotonic() - looked < HOST_STORE_RECHECK_SECONDS:',
     'if True:'),
    ('greg/capabilities.py', 'the keyring is asked every turn',
     'if _monotonic() - looked < HOST_STORE_RECHECK_SECONDS:',
     'if False:'),
    ('greg/capabilities.py', 'an absent key is asked for every turn',
     'if value is not None or keep:',
     'if value is not None:'),
    ('greg/capabilities.py', 'a key GREG never took is looked up',
     '        if name not in self._host_seen:\n            return None\n',
     '        if name not in self._host_seen:\n            return self._host_value(name)\n'),
    ('greg/body.py', 'a keyring key is taken twice',
     'before[handle] or digest for',
     'before[handle] for'),
    ('greg/models.py', 'a running build keeps a withdrawn key',
     'if withdrawn is not None and withdrawn():',
     'if False:'),
    ('greg/models.py', 'a replaced key stays in use',
     'return lambda: usable(handle) != held',
     'return lambda: usable(handle) is None'),
    ('greg/models.py', 'a keyring key counts as withdrawn at once',
     'held = before or usable(handle)',
     'held = before'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-credential-withdrawal-mutants-"))
