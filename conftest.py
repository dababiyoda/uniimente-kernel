import os, re, shutil, site, sys, tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# What a test may use of the machine that runs it. Nothing by default: without this, every test, and every process a
# test starts, has the home folder, the tokens and the keyring of whoever runs the suite. A test that needs one is
# run by naming it: GREG_TESTS_USE_HOST=home,credentials,agents (any of the three).
HOST_PARTS = ("home", "credentials", "agents")
CREDENTIAL = re.compile(r"(^|_)(API_?KEY|ACCESS_KEY(_ID)?|SECRET(_KEY)?|TOKEN|PASSWORD|PASSWD|CREDENTIALS?)(_FILE)?$")
MADE = []                              # the temporary homes this process made, and so the only ones it removes
AGENTS = ("SSH_AUTH_SOCK", "GPG_AGENT_INFO", "DISPLAY", "WAYLAND_DISPLAY")


def keep_off_the_host(environ, *, scratch=None) -> None:
    """Take the host's own resources out of ``environ``. It either does or raises, and then no test runs."""
    allowed = {part for part in environ.get("GREG_TESTS_USE_HOST", "").replace(" ", "").split(",") if part}
    if allowed - set(HOST_PARTS):
        raise RuntimeError(f"GREG_TESTS_USE_HOST names {sorted(allowed - set(HOST_PARTS))}; it takes {HOST_PARTS}")
    if "credentials" not in allowed:
        for name in [n for n in environ if CREDENTIAL.search(n.upper())]:
            del environ[name]
    if "agents" not in allowed:
        for name in AGENTS:
            environ.pop(name, None)
        environ["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"      # no keyring; unset, a client looks for the bus itself
    if "home" not in allowed:
        real = Path(environ.get("HOME") or Path.home())
        # Installed software, not personal data: packages of ``pip install --user`` and Playwright's browsers.
        environ.setdefault("PYTHONUSERBASE", site.getuserbase())
        environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(
            real / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "ms-playwright"))
        for name in [n for n in environ if re.fullmatch(r"XDG_(CONFIG|DATA|STATE|CACHE)_HOME|XDG_RUNTIME_DIR|GREG_HOME"
                                                        r"|GIT_CONFIG_(GLOBAL|COUNT|KEY_\d+|VALUE_\d+)", n)]:
            del environ[name]
        if scratch is None:
            scratch = tempfile.mkdtemp(prefix="greg-tests-home-")
            MADE.append(scratch)
        environ["HOME"] = scratch


keep_off_the_host(os.environ)          # at import: before any test module, or the program it imports, reads them


def pytest_configure(config):
    config.addinivalue_line("markers", "real_isolation: needs the real worker OS envelope (bubblewrap); skips "
                                       "without it unless GREG_REQUIRE_WORKER_ISOLATION=1")


def pytest_unconfigure(config):
    for home in MADE:
        shutil.rmtree(home, ignore_errors=True)


@pytest.fixture(autouse=True)
def _no_test_asks_the_keyring_of_whoever_runs_it(monkeypatch):
    """A handle the body's file does not hold is looked up in the host's own credential store. In a test that would be
    the store of the person running it, and a process the test did not start: here a host has none, unless the test
    puts one there (tests/unit/test_greg_host_credential_store.py)."""
    capabilities = sys.modules.get("greg.capabilities")
    if capabilities is not None:
        monkeypatch.setattr(capabilities, "MAC_KEYCHAIN", "/nonexistent/security")
        monkeypatch.setattr(capabilities, "LINUX_KEYRING", "/nonexistent/secret-tool")
