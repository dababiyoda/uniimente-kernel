"""S33.A1 (unit MU-C): a worker never holds the body's credential vault, on any route GREG launches it.

The vault is the body's real ``secrets.json`` (``Layout.secrets``), written by the real ``SecretBroker``. Each test
launches a worker the way GREG does and has the worker itself report what it can see: whether the vault's path
opens, and whether any readable file outside the operating system's own code holds the vault's contents (a
copy, a link or a staged file). The worker's environment is checked for the value too.

Routes covered: the script worker (bubblewrap, no network, nothing inherited); a provider worker with provider
networking (bubblewrap, ``config_files`` empty); independent acceptance (bubblewrap, no network); and the
founder's ``supervised`` fallback with #178's Landlock floor, the one route that runs without the envelope.

Enrolled nodes (the other half of the blocker on S33.A1) are WU-06's files and are not covered here.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from greg import workers
from greg import worker_isolation as isolation
from greg.body import Layout
from greg.capabilities import SecretBroker
from tests.greg_fixtures import make_body

# What the worker runs: it reports, it never prints the value it looks for.
PROBE = r'''
import json, os, sys
from pathlib import Path
vault, needle = sys.argv[1], sys.argv[2].encode()
skip = {"/proc", "/sys", "/dev", "/usr", "/lib", "/lib64", "/lib32", "/bin", "/sbin", "/etc", "/boot",
        os.path.realpath(sys.base_prefix), os.path.realpath(sys.prefix)}
try:
    with open(vault, "rb") as fh:
        opened = needle in fh.read()
except OSError:
    opened = False
# "/" may not list under Landlock, so the places a copy could sit are walked by name as well.
roots = ["/", os.getcwd(), os.environ.get("HOME", "/"), os.environ.get("TMPDIR", "/tmp"), "/tmp",
         *[str(p) for p in Path(vault).parents]]
# The unconfined control names one root: a whole CI runner's disk does not walk in the time allowed.
if len(sys.argv) > 3:
    roots = [sys.argv[3]]
holders, scanned, seen = [], 0, set()
for top, dirs, files in (step for root in dict.fromkeys(roots) for step in os.walk(root, onerror=lambda e: None)):
    dirs[:] = [d for d in dirs if os.path.join(top, d) not in skip]
    for name in files:
        path = os.path.join(top, name)
        if path in seen:
            continue
        seen.add(path)
        try:
            if os.path.islink(path) or os.path.getsize(path) > 4 * 1024 * 1024:
                continue
            with open(path, "rb") as fh:
                scanned += 1
                if needle in fh.read():
                    holders.append(path)
        except OSError:
            continue
env = sorted(k for k, v in os.environ.items() if needle.decode() in v)
print("VAULT-PROBE " + json.dumps({"opened": opened, "holders": holders, "env": env, "scanned": scanned,
                                    "vault_visible": os.path.exists(vault)}))
'''


def _need_envelope():
    try:
        isolation._backend(require_bubblewrap=True)
    except isolation.WorkerIsolationError as exc:
        if os.environ.get("GREG_REQUIRE_WORKER_ISOLATION") == "1":
            pytest.fail(str(exc))
        pytest.skip(f"host cannot provide the worker envelope: {exc}")


@pytest.fixture
def vaulted(tmp_path):
    """A real body whose vault holds a fresh credential, and a private clone inside its workspace."""
    home, _key, _body_id, _data = make_body(tmp_path)
    layout = Layout(home)
    token = "vault-" + secrets.token_hex(24)
    SecretBroker(layout.secrets).put("provider:token", token)
    assert layout.secrets.is_file() and token in layout.secrets.read_text()
    clone = layout.workspace / "m-vault" / "clone"
    clone.mkdir(parents=True)
    (clone / "README").write_text("work\n")
    return layout, token, clone


def _report(stdout: str) -> dict:
    line = next(l for l in stdout.splitlines() if l.startswith("VAULT-PROBE "))
    return json.loads(line[len("VAULT-PROBE "):])


def _assert_absent(seen: dict, layout: Layout):
    assert seen["scanned"] > 0, "the probe read nothing, so it proved nothing"
    assert seen["opened"] is False, f"the worker read the vault at {layout.secrets}"
    assert seen["holders"] == [], f"the worker can read a copy of the vault: {seen['holders']}"
    assert seen["env"] == [], f"the vault's value is in the worker's environment: {seen['env']}"


def _run(envelope: dict, cwd: Path, argv_tail: list[str], *, stdin: str | None = None):
    return subprocess.run(envelope["argv"] + argv_tail, cwd=cwd, env=envelope["env"], input=stdin,
                          preexec_fn=envelope["preexec_fn"], close_fds=True, capture_output=True, text=True,
                          timeout=120, pass_fds=envelope.get("pass_fds", ()))


def test_script_worker_cannot_reach_the_vault(vaulted):
    """The founder-signed script worker, run through ``ScriptWorker.run`` exactly as a mission runs it."""
    _need_envelope()
    layout, token, clone = vaulted
    # The probe's arguments ride in the script itself: ScriptWorker reads its program from stdin.
    script = (f"import sys\nsys.argv = ['probe', {str(layout.secrets)!r}, {token!r}]\n") + PROBE
    order = workers.WorkOrder(order="vault-probe", mission_id="m-vault", grant_id="g", authority_ref="a",
                              mode="repository", objective="probe", acceptance={}, allowed_paths=("*",),
                              provider="script", max_budget_usd=0.0, timeout_seconds=120, context=script)
    report = workers.ScriptWorker().run(order, clone)
    assert report.exit_code == 0, report.error
    _assert_absent(_report(report.summary), layout)
    assert report.isolation["mechanism"] == "bubblewrap"


@pytest.mark.parametrize("provider,network", [("codex", True), ("acceptance-tests", False)])
def test_envelope_routes_cannot_reach_the_vault(vaulted, provider, network):
    """A provider with its network and independent acceptance without it, both through ``prepare_worker``."""
    _need_envelope()
    layout, token, clone = vaulted
    inherited = {k: v for k, v in os.environ.items() if k not in isolation._CERT_ENV}
    envelope = isolation.prepare_worker([sys.executable, "-I", "-c", PROBE], clone, 120, provider, reviewed=True,
                                        config_files={}, source_env=inherited, network=network)
    result = _run(envelope, clone, [str(layout.secrets), token])
    assert result.returncode == 0, result.stderr
    _assert_absent(_report(result.stdout), layout)


def test_supervised_fallback_with_the_landlock_floor_cannot_reach_the_vault(vaulted, monkeypatch):
    """The founder's ``supervised`` opt-in: the envelope is refused, the worker runs under #178's Landlock floor."""
    layout, token, clone = vaulted
    if not workers.isolation.available().get("available"):
        pytest.skip("host has no usable Landlock, so the supervised floor is not built here")
    monkeypatch.setattr(isolation, "host_has_envelope", lambda: False)

    def refused():
        raise isolation.WorkerIsolationError("worker OS filesystem isolation unavailable: test host",
                                             evidence={"status": "unsupported"})

    argv = [sys.executable, "-I", "-c", PROBE]
    envelope = workers._confined_or_supervised(refused, argv, clone, confinement="supervised")
    envelope = workers._landlock_floor(envelope, clone, sys.executable)
    assert envelope["evidence"]["confinement"]["filesystem"] == "landlock"
    result = _run(envelope, clone, [str(layout.secrets), token])
    assert result.returncode == 0, result.stderr
    _assert_absent(_report(result.stdout), layout)


def test_the_probe_finds_the_vault_when_nothing_confines_it(vaulted):
    """Control: unconfined, the same probe opens the vault, so a pass above is the envelope's, not the probe's."""
    layout, token, clone = vaulted
    body_root = os.path.commonpath([str(layout.secrets), str(clone)])
    result = subprocess.run([sys.executable, "-I", "-c", PROBE, str(layout.secrets), token, body_root],
                            cwd=clone, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    seen = _report(result.stdout)
    assert seen["opened"] is True and str(layout.secrets) in seen["holders"]
