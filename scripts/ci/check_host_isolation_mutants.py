"""Each rule that keeps the suite off the machine that runs it fails its test when removed. Runner: mutation_harness.py.
No fault here may change which folder is removed: such a fault would delete a real home."""
from mutation_harness import run

TESTS = "tests/unit/test_tests_stay_off_the_host.py"
CONFTEST = "conftest.py"
MUTANTS = [
    (CONFTEST, "nothing is taken out", "\nkeep_off_the_host(os.environ) ", "\npass "),
    (CONFTEST, "credentials stay", '            del environ[name]\n    if "agents"', '            pass\n    if "agents"'),
    (CONFTEST, "agents stay", "            environ.pop(name, None)\n", "            pass\n"),
    (CONFTEST, "the keyring stays in reach", 'environ["DBUS_SESSION_BUS_ADDRESS"] = "disabled:" ', "pass "),
    (CONFTEST, "the home stays", '        environ["HOME"] = scratch\n', ""),
    (CONFTEST, "folders named beside the home stay", "            del environ[name]\n        if scratch",
     "            pass\n        if scratch"),
    (CONFTEST, "an unknown name is ignored", "    if allowed - set(HOST_PARTS):\n", "    if False:\n"),
    (CONFTEST, "the temporary home is left behind", "    for home in MADE:\n", "    for home in []:\n"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-host-isolation-mutants-"))
