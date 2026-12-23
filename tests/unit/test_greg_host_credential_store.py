"""Credentials kept in the host's own store (directive section 33, ask S33.A3: "Use secure host-native or equivalent
credential storage"). On Linux that is the freedesktop Secret Service, read with libsecret's ``secret-tool``.

The first test runs a real one: a private D-Bus session, a GNOME Keyring daemon unlocked in a temporary home, and the
real ``secret-tool``. It is skipped where they are not installed; Canonical CI installs them. The others put a stand-in
at the client's path, to reach what a healthy keyring never does: a locked store that waits, a failure, a non-Linux
host. No test touches the credentials of the person running it.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

import pytest

from greg import capabilities
from greg.capabilities import CapabilityError, SecretBroker, host_store_lookup

ROOT = Path(__file__).resolve().parents[2]
NEEDS = ("dbus-run-session", "gnome-keyring-daemon", "secret-tool")
SESSION = """
printf 'test-only-password' | gnome-keyring-daemon --unlock --components=secrets >/dev/null 2>&1
for _ in $(seq 50); do secret-tool search --all probe probe >/dev/null 2>&1 && break; sleep 0.1; done
printf 'from-the-keyring' | secret-tool store --label=GREG service uniimente.greg account openai_api_key || exit 3
printf 'someone-elses' | secret-tool store --label=other service another.app account anthropic_api_key || exit 3
"$PYTHON" -c "$PROBE"
"""
PROBE = """
import json, os, pathlib
from greg.capabilities import CapabilityError, SecretBroker
broker = SecretBroker(pathlib.Path(os.environ["HOME"]) / "secrets.json")
def ask(name, declared=None):
    try:
        return broker.resolve(name, declared=(name,) if declared is None else declared)
    except CapabilityError as exc:
        return "refused: " + str(exc)
out = {"kept": ask("openai_api_key"), "undeclared": ask("openai_api_key", ()),
       "another_app": ask("anthropic_api_key"), "file_written": broker.path.exists()}
broker.put("openai_api_key", "from-the-file")
out["both"] = ask("openai_api_key")
if os.environ["CONFINED"]:            # what a tool server GREG confines gets from the same unlocked keyring
    import subprocess
    from foundry.systems.relay_door import namespace_argv
    inside = subprocess.run(namespace_argv(chdir="/", tmp_roots=()) + ["/usr/bin/secret-tool", "lookup", "service",
                            "uniimente.greg", "account", "openai_api_key"], capture_output=True, text=True, timeout=30)
    out["confined"] = [inside.returncode, inside.stdout, "onnect" in inside.stderr]
print("RESULT " + json.dumps(out))
"""


def namespaces_work() -> bool:
    bwrap = shutil.which("bwrap")
    return bool(bwrap) and subprocess.run([bwrap, "--unshare-user", "--unshare-net", "--ro-bind", "/", "/", "--",
                                           "/usr/bin/true"], capture_output=True, timeout=10).returncode == 0


@pytest.mark.skipif(not sys.platform.startswith("linux") or not all(shutil.which(n) for n in NEEDS),
                    reason="needs " + ", ".join(NEEDS))
def test_a_credential_kept_in_a_real_linux_keyring_is_read_for_the_capability_that_declares_it(tmp_path):
    import json
    for name in ("run", "data"):
        (tmp_path / name).mkdir(mode=0o700)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / "run"),
           "XDG_DATA_HOME": str(tmp_path / "data"), "PYTHONPATH": str(ROOT), "PYTHON": sys.executable, "PROBE": PROBE,
           "CONFINED": "1" if namespaces_work() else ""}
    run = subprocess.run(["dbus-run-session", "--", "sh", "-c", SESSION], cwd=tmp_path, env=env, capture_output=True,
                         text=True, timeout=60)
    [line] = [x for x in run.stdout.splitlines() if x.startswith("RESULT ")] or [pytest.fail(run.stdout + run.stderr)]
    result = json.loads(line[7:])
    if env["CONFINED"]:
        assert result.pop("confined") == [1, "", True]                        # it could not connect, so read nothing
    assert result == {
        "kept": "from-the-keyring", "file_written": False,                    # read where it is, never copied out
        "undeclared": "refused: credential 'openai_api_key' not declared by this capability",
        "another_app": "refused: credential 'anthropic_api_key' unavailable",  # only the uniimente.greg service
        "both": "from-the-file"}


def stand_in(tmp_path, monkeypatch, script: str) -> SecretBroker:
    client = tmp_path / "secret-tool"
    client.write_text("#!/bin/sh\n" + script)
    client.chmod(0o755)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(capabilities, "LINUX_KEYRING", str(client))
    return SecretBroker(tmp_path / "secrets.json")


def test_the_lookup_names_the_service_and_the_handle_and_carries_no_value(tmp_path, monkeypatch):
    broker = stand_in(tmp_path, monkeypatch, f'echo "$@" > {tmp_path}/asked\necho kept-value\n')
    assert broker.resolve("github_token", declared=("github_token",)) == "kept-value"
    assert (tmp_path / "asked").read_text() == "lookup service uniimente.greg account github_token\n"
    (tmp_path / "asked").unlink()
    with pytest.raises(CapabilityError, match="not declared"):
        broker.resolve("github_token", declared=())
    assert not (tmp_path / "asked").exists()                                  # an undeclared handle asks nothing


@pytest.mark.parametrize("script", ["exit 1\n", "echo half-a-secret\nexit 1\n", "exit 0\n", "echo\n",
                                    "printf 'half-a-secret'\nexec sleep 30\n", "printf '\\377\\376'\n"])
def test_a_store_that_fails_waits_or_answers_nothing_is_an_unavailable_credential(tmp_path, monkeypatch, script):
    """A locked store waits for its owner; the lookup ends, and what it had printed reaches no message."""
    monkeypatch.setattr(capabilities, "HOST_STORE_SECONDS", 0.5)
    broker = stand_in(tmp_path, monkeypatch, script)
    with pytest.raises(CapabilityError, match="^credential 'github_token' unavailable$") as caught:
        broker.resolve("github_token", declared=("github_token",))
    assert "half-a-secret" not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__context__ is None


def test_a_host_with_no_store_is_not_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(capabilities, "LINUX_KEYRING", str(tmp_path / "absent"))
    assert host_store_lookup("uniimente.greg", "github_token") is None
    with pytest.raises(CapabilityError, match="unavailable"):
        SecretBroker(tmp_path / "secrets.json").resolve("github_token", declared=("github_token",))


def test_the_mac_lookup_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(capabilities, "MAC_KEYCHAIN", sys.executable)          # any file that exists
    assert host_store_lookup("uniimente.greg", "github_token")[1:] == [
        "find-generic-password", "-s", "uniimente.greg", "-a", "github_token", "-w"]
