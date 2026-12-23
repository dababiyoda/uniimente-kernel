import os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def pytest_configure(config):
    config.addinivalue_line("markers", "real_isolation: needs the real worker OS envelope (bubblewrap); skips "
                                       "without it unless GREG_REQUIRE_WORKER_ISOLATION=1")


@pytest.fixture(autouse=True)
def _no_test_asks_the_keyring_of_whoever_runs_it(monkeypatch):
    """A handle the body's file does not hold is looked up in the host's own credential store. In a test that would be
    the store of the person running it, and a process the test did not start: here a host has none, unless the test
    puts one there (tests/unit/test_greg_host_credential_store.py)."""
    capabilities = sys.modules.get("greg.capabilities")
    if capabilities is not None:
        monkeypatch.setattr(capabilities, "MAC_KEYCHAIN", "/nonexistent/security")
        monkeypatch.setattr(capabilities, "LINUX_KEYRING", "/nonexistent/secret-tool")
