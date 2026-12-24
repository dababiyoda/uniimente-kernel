"""Shared GREG test fixtures: a real body, a real Ed25519 founder key, signed commands.

The founder key here is a test key generated per test. It is real cryptography but
it is NOT Alfonso's key; no test claims founder authentication of a real person.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket
import subprocess

from greg.body import Body, init_body
from greg.founder import generate_founder_key, load_founder_key, sign_command


class Clock:
    def __init__(self, start: datetime | None = None):
        self.now = start or datetime.now(timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += timedelta(seconds=seconds)


def host_worker_confinement() -> str:
    """The founder's worker setting a test body takes to run the real worker path on this host: the default
    (``required``) where the bubblewrap envelope works, else ``supervised``, under which a worker the envelope cannot
    host runs with #178's Landlock grants as its floor, the choice a founder makes on such a host (CI runners, where
    bwrap's network namespace is refused). Tests about the setting itself pass it explicitly."""
    from greg.worker_isolation import WorkerIsolationError, _backend
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError:
        return "supervised"
    return "required"


def supervised_floor(monkeypatch) -> str:
    """Run the worker path as on a host without the bubblewrap envelope: ``supervised``, Landlock as its floor.

    For tests of what supervision itself must do (decision 2's lease: the sweep that kills a worker's escaped
    process tree by its lease token). Inside the envelope the worker has its own PID namespace, dies with it and
    sees only the envelope's read roots, so a stand-in script in a test's temporary folder cannot start there and
    host PIDs it records mean nothing; the envelope's own cleanup is covered by test_one_machine_ten_steps."""
    from greg import worker_isolation
    real = worker_isolation._backend

    def no_envelope(*, require_bubblewrap=False):
        if require_bubblewrap:
            raise worker_isolation.WorkerIsolationError(
                "worker OS filesystem isolation unavailable: bubblewrap is unavailable on this host (test)",
                evidence={"status": "unsupported", "reason": "test: supervised floor",
                          "network": "provider-network-required"})
        return real(require_bubblewrap=False)
    monkeypatch.setattr(worker_isolation, "_backend", no_envelope)
    return "supervised"


def without_host_certificates(monkeypatch) -> None:
    """For a test that launches a worker and is not about certificates.

    A worker may only be given a certificate file from the system's certificate folders (greg.worker_isolation), and a
    machine behind an inspecting proxy often names one elsewhere (here /root/.ccr). The launch is then refused, which
    is right, and the test fails for a reason that is not its subject. An operator of such a machine puts the proxy's
    certificate in /usr/local/share/ca-certificates; verification stays on either way."""
    from greg.worker_isolation import _CERT_ENV
    for name in _CERT_ENV:
        monkeypatch.delenv(name, raising=False)


def make_body(tmp: Path, *, read_roots=None, worker_confinement: str = "required", passphrase: bytes | None = None):
    tmp = Path(tmp)
    data = tmp / "data"
    data.mkdir(exist_ok=True)
    home = tmp / "body"
    config = init_body(home, read_roots=[str(p) for p in (read_roots or [data])],
                       worker_confinement=worker_confinement)
    public = generate_founder_key(tmp / "founder.pem", passphrase)
    key = load_founder_key(tmp / "founder.pem", passphrase)
    with Body(home) as body:
        body.enroll_founder(public)
    return home, key, config["body_id"], data


TEST_PASSPHRASE = b"test passphrase, not Alfonso's"


def attest_founder_tier(home: Path, keyfile: Path, passphrase: bytes, monkeypatch) -> list:
    """Run ``greg founder attest`` exactly as the founder would, against a passphrase-protected key.

    It proves the custody check and the attestation path work. It does not make a test key
    Alfonso's: the body cannot tell the two apart (greg/metrics.py founder_tier, residual).
    """
    import contextlib
    import io
    from greg import cli
    monkeypatch.setenv("GREG_FOUNDER_PASSPHRASE", passphrase.decode())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cli.main(["--home", str(home), "founder", "attest", "--key", str(keyfile)]) == 0
    monkeypatch.delenv("GREG_FOUNDER_PASSPHRASE")
    return [Path(line) for line in out.getvalue().split()]


SUB_TEST = "from pkg.calc import sub\n\n\ndef test_the_founders_case():\n    assert sub(5, 2) == 3\n"


def founder_test(repo: Path, text: str = SUB_TEST, path: str = "tests/test_founder.py") -> list[list[str]]:
    """Commit the founder's own test to a fixture repository before any work is ordered; the ``tests`` that name it.

    It is the independent evidence a repository work order is accepted on (acceptance I.G10): the worker's clone starts
    from this commit and the appraisal judges the change by the file as it stood here."""
    from greg.templates import frozen_pytest
    target = Path(repo) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    for args in (["add", "--", path], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "founder test"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    return [frozen_pytest(path)]


def accepted_on_founder_evidence(outputs) -> list[str]:
    """The repository work orders these receipt outputs show ACCEPTED, each time on the founder's named test held by the
    evaluator and never on the worker's tests alone or on a founder's judgment."""
    accepted = [o for o in outputs if isinstance(o, dict) and o.get("verdict") == "ACCEPTED" and "held_tests" in o
                and o.get("independent_tests")]
    for o in accepted:
        assert [r["outcome"] for r in o["held_tests"]] == ["VERIFIED"], o["acceptance_basis"]
        assert "founder judgment" not in o["acceptance_basis"], o["acceptance_basis"]
    return sorted({o["order"] for o in accepted})


# The founder's own check of a recorded staffing plan. It proves the optimum another way than the worker's test does
# (that one enumerates assignments): no plan can staff more than any cut of workers and orders lets through.
PLAN_TEST = '''"""The founder's check of plan/plan.json against problem.json."""
from itertools import chain, combinations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_plan_is_feasible_and_meets_the_tightest_cut():
    problem = json.loads((ROOT / "problem.json").read_text())
    plan = json.loads((ROOT / "plan" / "plan.json").read_text())
    workers = {w["id"]: w for w in problem["workers"]}
    orders = {o["id"]: o for o in problem["orders"]}
    used, served = dict.fromkeys(workers, 0), dict.fromkeys(orders, 0)
    for worker, order, units in plan["assignment"]:
        assert units > 0 and orders[order]["skill"] in workers[worker]["skills"]
        used[worker] += units
        served[order] += units
    assert all(used[w] <= workers[w]["capacity"] for w in workers)
    assert all(served[o] <= orders[o]["demand"] for o in orders)
    cuts = []
    for kept in chain.from_iterable(combinations(orders, n) for n in range(len(orders) + 1)):
        able = [w for w in workers.values() if any(orders[o]["skill"] in w["skills"] for o in kept)]
        cuts.append(sum(w["capacity"] for w in able) + sum(orders[o]["demand"] for o in orders if o not in kept))
    assert sum(served.values()) == plan["staffed"] == min(cuts)
'''
PLAN_NAMED = "tests/test_founder_plan.py"


def horizon(days: float = 2) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def mission(mission_id: str, *, checks: list, strategies: list, capabilities: list, targets=("fs:*", "workspace:*"),
            ceiling="internal_write", closure=None, budget=0.0, auto_attach=False, priority=50) -> dict:
    spec = {"mission_id": mission_id, "founder_expression": f"test founder words for {mission_id}",
            "intended_effect": f"observable effect of {mission_id}", "priority": priority,
            "closure": closure or {"kind": "bounded"}, "success_checks": checks, "strategies": strategies,
            "light_cone": {"capabilities": capabilities, "targets": list(targets), "max_consequence_class": ceiling,
                           "budget_usd": budget, "horizon": horizon()}}
    if auto_attach:
        spec["auto_attach"] = {"max_consequence_class": "read_only"}
    return spec


def note_check(check_id: str, path: Path, text: str) -> dict:
    return {"check_id": check_id, "description": f"{path.name} contains {text}",
            "sensor": {"capability": "fs.read", "params": {"path": str(path)}, "target": f"fs:{path.name}"},
            "predicate": {"op": "contains", "field": "text", "value": text}}


def write_strategy(action_id: str, relative: str, content: str, advances: list, **extra) -> dict:
    return {"action_id": action_id, "capability": "fs.write",
            "params": {"relative_path": relative, "content": content}, "target": f"workspace:{relative}",
            "advances": advances, "rationale": f"write {relative}", **extra}


def workspace(home: Path, mission_id: str) -> Path:
    return Path(home).resolve() / "workspace" / mission_id.replace(":", "_")


def signed(key, body_id: str, kind: str, body: dict, **kw) -> dict:
    return sign_command(key, kind, body, body_id=body_id, **kw)


def drop(home: Path, envelope: dict, name: str | None = None) -> Path:
    """As GREG's own writers do: written beside, then renamed, so a running body never reads half a command."""
    path = Path(home) / "inbox" / (name or f"{envelope['nonce']}.json")
    part = path.with_name(path.name + ".tmp")
    part.write_text(json.dumps(envelope))
    return part.replace(path)


class FakeServer(socket.socket):
    """A loopback listener whose thread sits in ``accept()``. ``close()`` wakes that thread first.

    Closing the descriptor alone leaves the thread asleep on its number. The kernel can restart the call, and by then
    the number may belong to the next test's server, whose connection the old thread then takes and drops."""

    def __init__(self, address: str = "127.0.0.1"):
        super().__init__()
        self.bind((address, 0))
        self.listen(8)

    def close(self):
        try:
            self.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        super().close()
