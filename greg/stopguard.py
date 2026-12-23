"""STOP that does not depend on the Body: a second process that alone issues the Body's right to act.

Before this, a founder's BODY_STOP was a file in the inbox. It took effect when the Body read it, so a hung, frozen or
misbehaving Body could not be stopped from the phone, and a child it had lost went on running. Here a separate process
(``greg guard run``, its own supervisor unit) does three things and nothing else:

1. **Lease.** The Body may act only under a lease this process signs: bound to one process (pid and start time) of one
   body home, valid ``LEASE_SECONDS`` on the machine's own monotonic clock, renewed while no STOP stands. A Body that
   cannot read a valid lease dispatches nothing and its running workers are ended (Body._stop_flag). A dead guard, a
   deleted lease and a guard that cannot read its own state all have that same effect.
2. **Stop.** It authenticates a signed BODY_STOP itself, from the founder's enrolled keys and delegated devices, then
   latches it, stops renewing, and ends the Body and every process descended from it: SIGTERM to the Body, SIGKILL to
   everything still alive ``GRACE_SECONDS`` later.
3. **Confirmation.** STOP is CONFIRMED only when none of those processes exists any more. Until then it is STOPPING.
   The record says how long it took, what was signalled and which dispatched actions have an unknown outcome.

The latch, the lease and the guard's key live in a directory beside the body home, never inside it. A backup of the
home does not hold them, so restoring one brings back neither a lease nor the state from before a STOP. The latch is
lifted only on this machine (``greg start --local``); no signed command lifts it, a device's or the founder's.

It issues no grant and approves nothing. It can only withhold.

Limits. The guard and the Body run as the same OS user, so code that fully controls that user could kill the guard or
read its key; a killed guard ends the lease, a stolen key does not. On Linux the Body adopts its detached descendants
(``adopt_orphans``), and one left behind by a killed Body is recognized by its working directory; it is missed only if
it detached, moved out of the workspace and lost the Body all between two looks. macOS has neither mechanism, so there
one whose parent dies between two looks is missed. An effect already
handed to another machine cannot be recalled: it is reported as unknown, never as prevented. Rolling back the whole
disk, this directory included, brings back what the disk held; only a witness outside the machine can show that.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from egregore.contracts import canonical_json
from greg.founder import FounderAuthError, FounderVerifier
from provenance.ledger import sha256_json

LEASE_SECONDS = 10.0
POLL_SECONDS = 0.25
GRACE_SECONDS = 8.0      # a healthy Body ends its workers and records their outcomes; then it is killed
MAX_STOP_BYTES = 64 * 1024
MAX_WAITING_STOPS = 500  # its own bound: a full command inbox never refuses a STOP
_DOMAIN = b"uniimente-greg-stop-guard-v1\n"


class GuardError(RuntimeError):
    pass


def machine_now() -> float:
    """Seconds on one clock every process of this machine shares, that no wall-clock change moves. On Linux it also
    counts sleep, so a lease never survives a suspended machine."""
    boottime = getattr(time, "CLOCK_BOOTTIME", None)
    return time.clock_gettime(boottime) if boottime is not None else time.monotonic()


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# -- processes -------------------------------------------------------------------------------------------------------

def processes() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, start identity) of every process that can still execute. A zombie cannot."""
    out = {}
    if sys.platform.startswith("linux"):
        for entry in os.listdir("/proc"):
            if entry.isdigit():
                try:
                    fields = Path(f"/proc/{entry}/stat").read_text().rsplit(")", 1)[1].split()
                except (OSError, IndexError):
                    continue
                if fields[0] not in ("Z", "X"):
                    out[int(entry)] = (int(fields[1]), fields[19])
        return out
    listed = subprocess.run(["/bin/ps", "-A", "-o", "pid=,ppid=,stat=,lstart="], capture_output=True, text=True,
                            timeout=10, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    if listed.returncode != 0:
        raise GuardError("the process table cannot be read; no STOP can be confirmed")
    for line in listed.stdout.splitlines():
        pid, parent, state, start = line.split(None, 3)
        if not state.startswith("Z"):
            out[int(pid)] = (int(parent), start.strip())
    return out


def start_of(pid: int) -> str | None:
    found = processes().get(pid)
    return found[1] if found else None


def _descendants(table: dict, roots: set[int]) -> set[int]:
    children: dict[int, list[int]] = {}
    for pid, (parent, _) in table.items():
        children.setdefault(parent, []).append(pid)
    found, queue = set(), list(roots)
    while queue:
        for child in children.get(queue.pop(), ()):
            if child not in found and child not in roots:
                found.add(child)
                queue.append(child)
    return found


def _abandoned(table: dict, home: Path) -> set[int]:
    """Linux: processes left to init whose working directory is inside ``home``, this body's workspace. A Body killed right after a
    worker detached a child leaves one that no look ever saw as its descendant; nothing else is started there and
    then abandoned to init (a shell or an editor the founder opened there still has its own parent)."""
    if not sys.platform.startswith("linux"):
        return set()

    def init(pid: int) -> bool:
        if pid == 1:
            return True
        try:
            return Path(f"/proc/{pid}/comm").read_text().strip() == "systemd"     # systemd --user adopts them too
        except OSError:
            return False
    reapers = {parent for parent in {p for p, _ in table.values()} if init(parent)}
    found = set()
    for pid, (parent, _) in table.items():
        if parent in reapers:
            try:
                cwd = Path(os.readlink(f"/proc/{pid}/cwd").removesuffix(" (deleted)"))
            except OSError:
                continue
            if cwd == home or home in cwd.parents:
                found.add(pid)
    return found


def adopt_orphans() -> bool:
    """Linux: a process whose parent dies becomes the Body's child instead of init's, so a worker's descendant cannot
    leave the Body's tree by detaching, and neither the guard nor the Body's own exit misses it."""
    if not sys.platform.startswith("linux"):
        return False
    import ctypes
    return ctypes.CDLL("libc.so.6", use_errno=True).prctl(36, 1, 0, 0, 0) == 0     # PR_SET_CHILD_SUBREAPER


def end_descendants(keep: set[int] = frozenset()) -> list[int]:
    """SIGKILL every process descended from this one, except the trees rooted at ``keep``; repeated until none is left
    or two seconds pass, since a process can fork while it is being killed."""
    ended, deadline = set(), time.monotonic() + 2
    while time.monotonic() < deadline:
        table = processes()
        kept = set(keep) | _descendants(table, set(keep))
        left = _descendants(table, {os.getpid()}) - kept
        if not left:
            break
        for pid in left:
            try:
                os.kill(pid, signal.SIGKILL)
                ended.add(pid)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.02)
    return sorted(ended)


# -- files -----------------------------------------------------------------------------------------------------------

def _write(path: Path, value: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(value, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _message(kind: str, value: dict) -> bytes:
    return _DOMAIN + kind.encode() + b"\n" + canonical_json(
        {k: v for k, v in value.items() if k != "signature"}).encode("utf-8")


def _verified(public: str, kind: str, value) -> dict | None:
    """``value`` when the guard's key signed exactly it as a ``kind``, else None."""
    if not isinstance(value, dict) or not isinstance(value.get("signature"), str):
        return None
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(
            bytes.fromhex(value["signature"]), _message(kind, value))
    except (InvalidSignature, ValueError):
        return None
    return value


class Paths:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self.key, self.state = self.dir / "guard_ed25519.pem", self.dir / "state.json"
        self.lease, self.request = self.dir / "lease.json", self.dir / "request.json"
        self.members, self.keys = self.dir / "members.json", self.dir / "founder-keys.json"
        self.beat, self.stops = self.dir / "beat.json", self.dir / "stops"
        self.lock, self.running = self.dir / "lock", self.dir / "running.lock"


def configured(home: str | Path) -> dict | None:
    config = _read(Path(home) / "body.json")
    return config.get("stop_guard") if isinstance(config, dict) else None


def _settings(home: str | Path) -> dict:
    found = configured(home)
    if not found:
        raise GuardError("this body has no stop guard; run `greg guard init`")
    return found


@contextmanager
def _locked(paths: Paths):
    with open(paths.lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def init(home: str | Path, directory: str | Path | None = None) -> dict:
    """Local and explicit: give this body a guard. From then on it acts only under the guard's lease."""
    home = Path(home).expanduser().resolve()
    config = _read(home / "body.json")
    if not isinstance(config, dict):
        raise GuardError("no body here; run `greg init` first")
    if config.get("stop_guard") and not config["stop_guard"].get("restored"):
        raise GuardError("this body already has a stop guard")       # a restored body left its guard on the old machine
    directory = Path(directory).expanduser().resolve() if directory else home.with_name(home.name + ".guard")
    if directory == home or home in directory.parents:
        raise GuardError("the guard's directory must be outside the body home, or a backup would carry it")
    paths = Paths(directory)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        raise GuardError(f"{directory} already exists and may hold another guard's STOP; name a new --directory") from None
    paths.stops.mkdir(mode=0o700)
    key = Ed25519PrivateKey.generate()
    fd = os.open(paths.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()))
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    _save_state(paths, key, {"body_id": config["body_id"], "epoch": 1, "latched": False, "stop": None, "cleared": []})
    config["stop_guard"] = {"directory": str(directory), "public_key": public, "home": str(home)}
    _write(home / "body.json", config)
    return {**config["stop_guard"], "note": "restart the body and run `greg guard run`; until the guard runs, this "
                                            "body acts on nothing"}


def _key(paths: Paths) -> Ed25519PrivateKey:
    return serialization.load_pem_private_key(paths.key.read_bytes(), None)


def _save_state(paths: Paths, key, state: dict) -> None:
    state = {k: v for k, v in state.items() if k != "signature"}
    state["signature"] = key.sign(_message("state", state)).hex()
    _write(paths.state, state)


def _state(paths: Paths, public: str) -> dict:
    """The latch. Missing, damaged or not signed by the guard reads as stopped, never as free to run."""
    state = _verified(public, "state", _read(paths.state))
    return state or {"epoch": 0, "latched": True, "cleared": [], "unreadable": True,
                     "stop": {"origin": "guard state missing or altered", "digests": [], "latched_at": _iso()}}


# -- authentication --------------------------------------------------------------------------------------------------

def _verifier(home: Path, paths: Paths | None) -> FounderVerifier:
    """The founder and device keys as the ledger holds them now. A ledger that cannot be read (damaged, or its Body is
    what went wrong) must not take the founder's STOP with it, so the keys last read are used for that; they are the
    guard's own copy and serve STOP and reading the STOP's state only."""
    from greg.body import device_delegations, founder_keys, observe
    config = json.loads((home / "body.json").read_text())
    try:
        with observe(home, actor="spiffe://uniimente.internal/greg/stop-guard") as journal:
            keys = {"founder": founder_keys(journal), "devices": device_delegations(journal)}
        if paths is not None and _read(paths.keys) != keys:
            _write(paths.keys, keys)
    except Exception:       # noqa: BLE001 - whatever stopped the read, the last keys known still verify a STOP
        keys = _read(paths.keys) if paths is not None else None
        if not keys:
            raise
    return FounderVerifier(body_id=config["body_id"], enrolled=keys["founder"], devices=keys["devices"],
                           seen_nonce=lambda nonce: False)   # a repeated STOP is harmless; a lifted one is refused below


def authenticate(home: str | Path, envelope: dict, *, now: datetime | None = None) -> str:
    """The principal who signed this BODY_STOP; raises FounderAuthError otherwise."""
    home, settings = Path(home), configured(home)
    verifier = _verifier(home, Paths(settings["directory"]) if settings else None)
    env = verifier.verify(envelope, now=now, expected_kind="BODY_STOP")
    return verifier.principal(env, now=now)


def authenticate_read(home: str | Path, headers, *, path: str, now: datetime | None = None) -> str:
    settings = configured(home)
    return _verifier(Path(home), Paths(settings["directory"]) if settings else None).verify_read(
        headers, method="GET", path=path, now=now)


def deliver(home: str | Path, envelope: dict) -> bool:
    """Hand an authenticated BODY_STOP to the guard directly, past the Body's inbox. False when there is no guard."""
    settings = configured(home)
    if not settings:
        return False
    paths = Paths(settings["directory"])
    if len(list(paths.stops.glob("*.json"))) < MAX_WAITING_STOPS:
        _write(paths.stops / f"{sha256_json(envelope)[7:39]}.json", {"envelope": envelope, "received_at": _iso()})
    return True


# -- the Body's side ------------------------------------------------------------------------------------------------

class Lease:
    """What the Body asks before it acts. It reads; it cannot renew."""

    def __init__(self, settings: dict, home: Path, body_id: str):
        self.paths, self.public = Paths(settings["directory"]), settings["public_key"]
        self.home, self.body_id = str(home), body_id
        self.pid, self.start = os.getpid(), start_of(os.getpid())
        self._bytes, self._lease = None, None

    def request(self) -> None:
        try:
            _write(self.paths.request, {"home": self.home, "body_id": self.body_id, "pid": self.pid,
                                        "start": self.start})
        except OSError:
            pass         # no guard directory: no lease, and the Body says so

    def valid(self) -> bool:
        try:
            data = self.paths.lease.read_bytes()
        except OSError:
            return False
        if data != self._bytes:      # a worker's supervisor asks 20 times a second; verify a lease once
            try:
                value = json.loads(data)
            except ValueError:
                value = None
            self._lease, self._bytes = _verified(self.public, "lease", value), data
        lease = self._lease
        return (lease is not None and not lease.get("revoked") and lease["home"] == self.home
                and lease["body_id"] == self.body_id and lease["pid"] == self.pid and lease["start"] == self.start
                and lease["issued"] <= machine_now() < lease["expires"])


def lifted(settings: dict | None) -> list[dict]:
    """STOPs already enforced and lifted on this machine, as the guard signed them."""
    if not settings:
        return []
    state = _verified(settings["public_key"], "state", _read(Paths(settings["directory"]).state))
    return state["cleared"] if state else []


# -- the guard ------------------------------------------------------------------------------------------------------

class Guard:
    def __init__(self, home: str | Path, *, grace: float = GRACE_SECONDS):
        self.home = Path(home).expanduser().resolve()
        self.settings = _settings(self.home)
        self.paths, self.public, self.grace = Paths(self.settings["directory"]), self.settings["public_key"], grace
        self.key = _key(self.paths)
        self.body_id = json.loads((self.home / "body.json").read_text())["body_id"]
        held = _read(self.paths.members) or {}
        self.holder = tuple(held["holder"]) if held.get("holder") else None
        self.members = {(int(pid), start) for pid, start in held.get("members", [])}
        self.refused: set[tuple] = set()         # stop files that did not authenticate, by name and mtime
        self._saved, self._termed = None, {}

    # one look: leases, stops, enforcement
    def step(self) -> dict:
        table = processes()
        self._follow(table)
        found = self._stops()
        with _locked(self.paths):
            state = _state(self.paths, self.public)
            state = self._latch(state, found)
            if state["latched"]:
                self._revoke(state)
            else:
                self._renew(state, table)
        if state["latched"]:
            state = self._enforce(state)
        else:
            self._end_orphans(table)
        _write(self.paths.beat, {"at": machine_now(), "pid": os.getpid()})
        return state

    def _follow(self, table: dict) -> None:
        """Every process that descends from the leased Body, remembered after its parent is gone."""
        alive = {m for m in self.members if table.get(m[0], (0, None))[1] == m[1]}
        alive |= {(pid, table[pid][1]) for pid in _abandoned(table, self.home / "workspace")}
        roots = {pid for pid, _ in alive}
        self.members = alive | {(pid, table[pid][1]) for pid in _descendants(table, roots)}
        saved = {"holder": self.holder, "members": sorted(self.members)}
        if saved != self._saved:
            _write(self.paths.members, saved)
            self._saved = saved

    def _candidates(self):
        for path in sorted(self.paths.stops.glob("*.json")):
            yield path, True
        for path in sorted((self.home / "inbox").glob("*.json")):
            yield path, False

    def _stops(self) -> list[dict]:
        found = []
        for path, own in self._candidates():
            seen = (str(path), 0)
            try:
                info = path.stat()
                seen = (str(path), info.st_mtime_ns)
                if seen in self.refused or info.st_size > MAX_STOP_BYTES:
                    continue
                value = json.loads(path.read_text())
                envelope = value["envelope"] if own else value
                if envelope.get("kind") != "BODY_STOP":
                    self.refused.add(seen)
                    continue
            except FileNotFoundError:
                continue                       # the Body moved it: it has read it, and its STOP file says so
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                self.refused.add(seen)
                continue
            digest = sha256_json(envelope)
            try:
                principal = authenticate(self.home, envelope)
            except Exception as exc:           # noqa: BLE001 - a STOP nobody can authenticate stops nothing
                if isinstance(exc, (FounderAuthError, ValueError, KeyError, TypeError)):
                    self.refused.add(seen)
                    if own:
                        path.unlink(missing_ok=True)
                continue
            found.append({"digest": digest, "signer": principal, "requested_at": envelope["issued_at"],
                          "received_at": value.get("received_at") if own else None, "envelope": envelope,
                          "own": str(path) if own else None})
        if (self.home / "STOP").exists():
            found.append({"digest": None, "signer": "STOP file on this machine", "requested_at": None,
                          "received_at": None, "envelope": None, "own": None})
        return found

    def _latch(self, state: dict, found: list[dict]) -> dict:
        delivered = [f["own"] for f in found if f["own"]]
        lifted_digests = {d for c in state["cleared"] for d in c.get("digests", [])}
        found = [f for f in found if f["digest"] not in lifted_digests or f["digest"] is None]
        if state["latched"]:
            known = set(state["stop"].get("digests", []))
            late = [f for f in found if f["digest"] and f["digest"] not in known]
            if late:
                state["stop"]["digests"] = sorted(known | {f["digest"] for f in late})
                if not state.get("unreadable"):
                    _save_state(self.paths, self.key, state)
        elif found:
            signed = [f for f in found if f["digest"]]
            first = signed[0] if signed else found[0]
            state.update(latched=True, stop={
                "origin": first["signer"], "digests": sorted({f["digest"] for f in signed}),
                "requested_at": first["requested_at"], "received_at": first["received_at"],
                "envelope": first["envelope"], "latched_at": _iso(), "latched_mono": machine_now(),
                "confirmed_at": None, "signalled": [], "survivors": None})
            _save_state(self.paths, self.key, state)
        for path in delivered:                 # latched above, latched before, or lifted already
            Path(path).unlink(missing_ok=True)
        if state["latched"]:
            stop = self.home / "STOP"
            if not stop.exists():              # the Body's own, older check: its supervisor's restart exits on it
                _write(stop, {"reason": "stop guard", "origin": state["stop"]["origin"], "at": _iso(),
                              "clear_with": "greg start --local"})
        return state

    def _sign_lease(self, lease: dict) -> None:
        lease["signature"] = self.key.sign(_message("lease", lease)).hex()
        _write(self.paths.lease, lease)

    def _revoke(self, state: dict) -> None:
        current = _read(self.paths.lease)
        if current is not None and not current.get("revoked"):
            self._sign_lease({"revoked": True, "epoch": state["epoch"], "at": _iso()})

    def _renew(self, state: dict, table: dict) -> None:
        request = _read(self.paths.request)
        if self.holder is not None and table.get(self.holder[0], (0, None))[1] != self.holder[1]:
            self.holder = None
        if self.holder is None and isinstance(request, dict) and request.get("home") == str(self.home) \
                and request.get("body_id") == self.body_id and isinstance(request.get("pid"), int) \
                and request.get("start") and table.get(request["pid"], (0, None))[1] == request["start"]:
            self.holder = (request["pid"], request["start"])
            self.members.add(self.holder)
        if self.holder is None:
            return
        now, current = machine_now(), _verified(self.public, "lease", _read(self.paths.lease))
        if current and not current.get("revoked") and (current["pid"], current["start"]) == self.holder \
                and current["epoch"] == state["epoch"] and now + LEASE_SECONDS * 2 / 3 < current["expires"]:
            return
        self._sign_lease({"revoked": False, "epoch": state["epoch"], "home": str(self.home), "body_id": self.body_id,
                          "pid": self.holder[0], "start": self.holder[1], "issued": now,
                          "expires": now + LEASE_SECONDS})

    def _kill(self, member: tuple, sig: int) -> bool:
        if start_of(member[0]) != member[1]:   # the pid now names another process
            return False
        try:
            os.kill(member[0], sig)
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def _end_orphans(self, table: dict) -> None:
        """The Body is gone and what it started is not: its right to run ended with the Body's."""
        if self.holder is None or table.get(self.holder[0], (0, None))[1] != self.holder[1]:
            for member in sorted(self.members):
                if member != self.holder:
                    self._kill(member, signal.SIGKILL)

    def _enforce(self, state: dict) -> dict:
        request, table = _read(self.paths.request), processes()
        if isinstance(request, dict) and isinstance(request.get("pid"), int) and request.get("home") == str(self.home) \
                and request.get("start") and table.get(request["pid"], (0, None))[1] == request["start"]:
            self.members.add((request["pid"], request["start"]))     # a Body started while stopped
            self.holder = (request["pid"], request["start"])
        self._follow(table)
        now, stop, signalled = machine_now(), state["stop"], []
        body_alive = self.holder in self.members
        for member in sorted(self.members):
            first = self._termed.get(member)
            if member == self.holder and first is None:
                self._termed[member] = now
                if self._kill(member, signal.SIGTERM):
                    signalled.append({"pid": member[0], "signal": "SIGTERM", "at": _iso()})
            elif member == self.holder and now - first >= self.grace or \
                    member != self.holder and (not body_alive or now - self._termed.get(self.holder, now) >= self.grace):
                if self._kill(member, signal.SIGKILL):
                    signalled.append({"pid": member[0], "signal": "SIGKILL", "at": _iso()})
        alive = self._alive()
        changed = bool(signalled)
        stop.setdefault("signalled", []).extend(signalled)
        if stop.get("survivors") != alive:
            stop["survivors"], changed = alive, True
        if alive and stop.get("confirmed_at"):       # something started again under a standing STOP
            stop["reopened"] = stop.get("reopened", 0) + 1
            stop["confirmed_at"], changed = None, True
        elif not alive and not stop.get("confirmed_at"):
            stop["confirmed_at"], changed = _iso(), True
            stop.setdefault("first_confirmed_at", stop["confirmed_at"])
            if stop.get("latched_mono") is not None:
                stop.setdefault("latch_to_confirmed_seconds", round(machine_now() - stop["latched_mono"], 3))
            stop["effects"] = effects(self.home, stop["latched_at"])
        if changed and not state.get("unreadable"):
            with _locked(self.paths):
                current = _state(self.paths, self.public)
                if current["latched"] and current["epoch"] == state["epoch"]:      # not lifted meanwhile
                    _save_state(self.paths, self.key, state)
        return state

    def _alive(self) -> list[int]:
        self._follow(processes())
        return sorted(pid for pid, _ in self.members)

    def run(self, *, max_seconds: float | None = None) -> int:
        with open(self.paths.running, "a") as only:
            try:
                fcntl.flock(only, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise GuardError("another guard already runs for this body") from exc
            ended = False

            def end(signum, frame):
                nonlocal ended
                ended = True
            signal.signal(signal.SIGTERM, end)
            signal.signal(signal.SIGINT, end)
            began = machine_now()
            while not ended and (max_seconds is None or machine_now() - began < max_seconds):
                self.step()
                time.sleep(POLL_SECONDS)
        return 0


def effects(home: Path, latched_at: str) -> dict:
    """What STOP could not undo, read from the ledger after nothing runs: every dispatch without a recorded outcome
    (it may have happened; the Body reconciles it after resumption), and every dispatch begun after the latch."""
    from greg.body import observe
    from greg.founder import instant
    try:
        with observe(home, actor="spiffe://uniimente.internal/greg/stop-guard") as journal:
            recorded = {(e.payload.get("mission_id"), e.payload.get("action_id"), e.payload.get("attempt"))
                        for e in journal.replay("mission.action")}
            unknown, after = [], []
            for event in journal.replay("mission.dispatching"):
                p = event.payload
                item = {k: p.get(k) for k in ("mission_id", "action_id", "attempt", "capability")}
                if (p.get("mission_id"), p.get("action_id"), p.get("attempt")) not in recorded:
                    unknown.append(item)
                if instant(event.occurred_at) > instant(latched_at):
                    after.append(item)
    except Exception as exc:   # noqa: BLE001 - the processes are gone either way; say what is not known
        return {"read": False, "why": str(exc)[:300]}
    return {"read": True, "outcome_unknown": unknown, "dispatched_after_stop": after}


def lift(home: str | Path) -> dict | None:
    """This machine's own authority: let the body run again. The lifted STOP can never be used twice."""
    home = Path(home).expanduser().resolve()
    settings = configured(home)
    stop_file = home / "STOP"
    if not settings:
        stop_file.unlink(missing_ok=True)
        return None
    paths = Paths(settings["directory"])
    with _locked(paths):
        state = _state(paths, settings["public_key"])
        stop_file.unlink(missing_ok=True)
        if not state["latched"]:
            return None
        record = {**state["stop"], "lifted_at": _iso()}
        state = {"body_id": json.loads((home / "body.json").read_text())["body_id"], "epoch": state["epoch"] + 1,
                 "latched": False, "stop": None, "cleared": state["cleared"] + [record]}
        _save_state(paths, _key(paths), state)
    return record


def view(home: str | Path) -> dict:
    """The STOP as it stands, for the phone and ``greg guard status``."""
    settings = configured(home)
    stop_file = (Path(home) / "STOP").exists()
    if not settings:
        return {"guard": "NONE", "state": "UNCONFIRMED" if stop_file else "RUNNING", "stop_file_present": stop_file,
                "why": "no stop guard: a STOP takes effect when the body reads it, and nothing confirms it"}
    paths = Paths(settings["directory"])
    beat, state = _read(paths.beat), _state(paths, settings["public_key"])
    watching = isinstance(beat, dict) and 0 <= machine_now() - beat["at"] < LEASE_SECONDS
    stop = state["stop"]
    if state["latched"]:
        condition = "CONFIRMED" if stop.get("confirmed_at") and watching else "STOPPING" if watching else "UNCONFIRMED"
    else:
        condition = "RUNNING" if watching else "NO_LEASE"
    out = {"guard": "WATCHING" if watching else "NOT_RUNNING", "state": condition, "epoch": state["epoch"],
           "waiting": len(list(paths.stops.glob("*.json"))),
           "stop": {k: v for k, v in stop.items() if k not in ("envelope", "latched_mono")} if stop else None}
    if not watching:
        out["why"] = f"the guard is not running: the body's lease ends within {LEASE_SECONDS:.0f} s and it then acts " \
                     "on nothing, but nobody confirms that its processes are gone"
    return out
