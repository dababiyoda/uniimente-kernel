import os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def pytest_configure(config):
    config.addinivalue_line("markers", "real_isolation: needs the real worker OS envelope (bubblewrap); skips "
                                       "without it unless GREG_REQUIRE_WORKER_ISOLATION=1")
    config.addinivalue_line("markers", "live_integrity: judged by this checkout's real protected files")


@pytest.fixture(autouse=True)
def _protected_files_as_authorized(request, monkeypatch):
    """Tests of other mechanisms run as on a checkout whose protected files are what the founder authorized.

    A checkout with an unsigned change to one is in restricted mode, correctly, and every test of an external act
    would then report that one fact. It is reported where it belongs: by CI's integrity step and by the tests marked
    ``live_integrity``. Product code has no such switch, and a test that runs GREG in a subprocess gets none."""
    if request.node.get_closest_marker("live_integrity") is None:
        from greg import containment
        monkeypatch.setattr(containment, "read", lambda root=None: containment.Reading(containment.NORMAL))
