"""Each rule that keeps a confined program away from the host's own services (keyring, agents, system bus, container
engine) fails its test when removed. Needs bubblewrap namespaces: without them every test skips and none is caught.
Runner: mutation_harness.py."""
from mutation_harness import run

TESTS = "tests/unit/test_foundry_namespace_privacy.py"
DOOR = "foundry/systems/relay_door.py"
MUTANTS = [
    (DOOR, "/run stays visible", 'for p in ("/run", "/var/run") if Path(p).is_dir()', 'for p in ()'),
    (DOOR, "a runtime directory elsewhere stays visible",
     "        directories.add(str(Path(runtime).resolve()))\n", "        pass\n"),
    (DOOR, "a socket named by the environment is not covered", 'for a in ("--ro-bind", "/dev/null", f)],', "for a in ()],"),
    (DOOR, "only the first bus address is read",
     'os.environ.get("DBUS_SESSION_BUS_ADDRESS", "").split(";"):',
     'os.environ.get("DBUS_SESSION_BUS_ADDRESS", "").split(";")[:1]:'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-host-services-mutants-"))
