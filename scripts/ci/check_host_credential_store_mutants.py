"""Each rule of the host credential store lookup (S33.A3) fails its test when removed. Runner: mutation_harness.py."""
from mutation_harness import run

TESTS = "tests/unit/test_greg_host_credential_store.py"
C = "greg/capabilities.py"
MUTANTS = [
    (C, "the Linux keyring is not asked (before 2026-12-23)",
     'if Path(LINUX_KEYRING).exists() else None', 'if False else None'),
    (C, "an undeclared handle is looked up", "        if name not in declared:\n", "        if False:\n"),
    (C, "the lookup is not limited to this body's service",
     '"lookup", "service", service, "account", name]', '"lookup", "account", name]'),
    (C, "what a failed lookup printed is taken for the credential",
     "proc.returncode == 0 and proc.stdout.rstrip", "proc.stdout.rstrip"),
    (C, "an empty answer is a credential", 'proc.returncode == 0 and proc.stdout.rstrip("\\n"):', "proc.returncode == 0:"),
    (C, "a waiting store's exception reaches the caller",
     "except (subprocess.TimeoutExpired, OSError, UnicodeDecodeError):", "except OSError:"),
    (C, "a store that waits is waited for", "timeout=HOST_STORE_SECONDS)", "timeout=None)"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-host-credential-store-mutants-"))
