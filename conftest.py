import os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def pytest_configure(config):
    config.addinivalue_line("markers", "real_isolation: needs the real worker OS envelope (bubblewrap); skips "
                                       "without it unless GREG_REQUIRE_WORKER_ISOLATION=1")
    config.addinivalue_line("markers", "live_integrity: judged by this checkout's real protected files")


@pytest.fixture(scope="session", autouse=True)
def _as_authorized():
    """Tests of other mechanisms run as on a checkout whose protected files are what the founder authorized.

    A checkout with an unsigned change to one is in restricted mode, correctly, and every test of an external act
    would then report that one fact. It is reported where it belongs: by CI's integrity step and by the tests marked
    ``live_integrity``. Product code has no such switch, so a test that runs GREG in a subprocess gets none: it uses
    ``signed_checkout``. Session scope, because fixtures that outlive one test start bodies too."""
    from greg import containment
    real = containment.read
    containment.read = lambda root=None: containment.Reading(containment.NORMAL)
    yield real
    containment.read = real


@pytest.fixture(autouse=True)
def _live_integrity(request, monkeypatch, _as_authorized):
    if request.node.get_closest_marker("live_integrity") is not None:
        from greg import containment
        monkeypatch.setattr(containment, "read", _as_authorized)


@pytest.fixture(scope="module")
def signed_checkout(request, tmp_path_factory):
    """Point a module that runs real body processes at a checkout whose protected files are all authorized.

    When this checkout is one, that is this checkout. Otherwise it is a copy of it in which a throwaway test key
    signed the changed bytes: the product code is unmodified and verifies those signatures itself."""
    from tests.signed_checkout import build
    from greg import service
    root = build(tmp_path_factory)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(request.module, "ROOT", root)
        m.setattr(service, "KERNEL_ROOT", root)
        if hasattr(request.module, "ENV"):
            m.setitem(request.module.ENV, "PYTHONPATH", str(root))
        yield root


@pytest.fixture(autouse=True)
def _no_test_asks_the_keyring_of_whoever_runs_it(monkeypatch):
    """A handle the body's file does not hold is looked up in the host's own credential store. In a test that would be
    the store of the person running it, and a process the test did not start: here a host has none, unless the test
    puts one there (tests/unit/test_greg_host_credential_store.py)."""
    capabilities = sys.modules.get("greg.capabilities")
    if capabilities is not None:
        monkeypatch.setattr(capabilities, "MAC_KEYCHAIN", "/nonexistent/security")
        monkeypatch.setattr(capabilities, "LINUX_KEYRING", "/nonexistent/secret-tool")
