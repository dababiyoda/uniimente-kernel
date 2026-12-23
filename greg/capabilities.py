"""Capability broker: every tool, API, plugin and computer-use route GREG can use.

A capability is data plus one adapter function. Its manifest declares what it
does, what it can touch and how it fails; the embedded kernel CapabilityGenome is
validated by the canonical GenomeRegistry, so there is one capability-validation
owner. The broker never grants authority: invocation happens only through
``greg.authority.AuthorityOffice`` and the Kernel ConsequenceGate.

Lifecycle (building != installation != activation != authority):

    DISCOVERED -> VERIFIED -> ATTACHED  (usable inside a mission light cone)
                         \\-> QUARANTINED / DETACHED (retained, never deleted)

Computer-use route preference (structured before visual):
    api -> app_integration -> cli -> browser -> os_automation -> visual
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
import contextlib
import codecs
import errno
import fcntl
import glob
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from capabilities.genome import AuthorityEnvelope, CapabilityGenome, GenomeRegistry, CONSEQUENCE_CLASSES
from greg import egress, isolation
from policy import disclosure as consequence_disclosure

ROUTES = ("api", "app_integration", "cli", "browser", "os_automation", "visual", "internal")
# Spider-Web Compounding Rule (INTENT-2026-09-25-SPIDER-WEB-COMPOUNDING): every
# capability must strengthen at least one control point of the founder-intent ->
# verified-outcome transaction. The seven nodes are the rule's seven items.
SUPER_NODES = ("eligibility", "routing", "proof", "settlement", "reliability", "capability_formation",
               "compounding")
# evolution/spider_web.py judges strategies against four of them under older names;
# this is the one translation between the two vocabularies (tested, not imported).
STRATEGY_SUPER_NODES = {"eligibility": "eligibility", "default_routing": "routing",
                        "proof_and_truth": "proof", "cashflow_and_settlement": "settlement"}
STATES = ("DISCOVERED", "VERIFIED", "ATTACHED", "DETACHED", "QUARANTINED")
MAX_READ_BYTES = 256 * 1024
KERNEL_ROOT = Path(__file__).resolve().parents[1]


class CapabilityError(RuntimeError):
    """Capability unavailable, malformed, outside its manifest or failed.

    ``failure_class`` says what failed, typed where the failure is raised and never read back from
    the message (evolution.failure_analysis.FAILURE_CLASSES): ``executor_error`` (the capability
    itself), ``transient`` (the host or infrastructure: a timeout, unavailable isolation),
    ``budget_exceeded`` (a resource ceiling). Only ``executor_error`` is evidence against the
    capability; Genesis never quarantines or re-forms one for an outage. Untyped (None) is the
    default: most refusals are of the request or the world (bad input, a path outside the roots, a
    file over a ceiling), and a default must never count against a working capability; for those
    genesis.is_capability_fault reads only its explicit capability-fault wording."""

    def __init__(self, *args, failure_class: str | None = None):
        from evolution.failure_analysis import FAILURE_CLASSES
        if failure_class is not None and failure_class not in FAILURE_CLASSES:
            raise ValueError(f"unknown failure class {failure_class!r}")
        super().__init__(*args)
        self.failure_class = failure_class


# A capability whose executable is chosen when it runs names no path in ``binaries`` and is listed here instead:
# capability_id -> a function answering (available, why) each time ``CapabilityManifest.available`` is asked.
AVAILABLE_AT_CALL_TIME: dict = {}


UNCONFIRMED = {"effect": "Only this capability's builder says what it causes. Nobody else has confirmed that list is "
                         "complete, so it may do more, permanently.",
               "reversibility": "irreversible", "correction": "none is known"}


@dataclass
class CapabilityManifest:
    capability_id: str                 # e.g. "fs.read"
    version: str
    provider: str                      # "greg-builtin", "installed:/usr/bin/sha256sum", "api:github"
    function: str                      # functional tag used by Capability Genesis search
    description: str
    route: str
    consequence_class: str
    inputs: dict
    outputs: dict
    target_prefix: str                 # every target this capability touches starts with this
    network: str = "none"              # none | egress-allowlist | target-host-only | signed-hosts (named per mission)
    egress_allowlist: tuple = ()
    filesystem: str = "none"           # none | read-scoped | workspace-write | artifact-write | deliver-write
    credentials: tuple = ()            # secret handle names; values never enter manifests or ledger
    binaries: tuple = ()               # exact executables a CLI capability may run
    data_classes: tuple = ()
    budget_ceiling_usd: float = 0.0
    platforms: tuple = ("linux", "darwin")
    retry_safe: bool = False           # read-only and idempotent: an unknown outcome may be re-attempted
    strengthens: tuple = ()            # SUPER_NODES this capability reinforces (Spider-Web rule; required)
    target_from: str = ""              # param holding the URL whose host the signed target must name
    tests: tuple = ()
    provenance: dict = field(default_factory=dict)
    attach: str = "founder command or pre-authorized mission light cone"
    detach: str = "founder CAPABILITY_DETACH; in-flight work reconciles first"
    rollback: str = "detach; retained history is never rewritten"
    cognitive_profiles: tuple = ()
    cognitive_profile: dict = field(default_factory=dict)
    consequences: dict = field(default_factory=dict)   # external effects: {"parties": [...], "effects": [...]}

    def validate(self) -> list[str]:
        problems = []
        if self.route not in ROUTES:
            problems.append(f"unknown route {self.route!r}")
        if self.consequence_class not in CONSEQUENCE_CLASSES:
            problems.append(f"unknown consequence class {self.consequence_class!r}")
        if self.network not in ("none", "egress-allowlist", "target-host-only", "signed-hosts"):
            problems.append("network must be none, egress-allowlist, target-host-only or signed-hosts")
        if (self.network == "target-host-only") != bool(self.target_from):
            problems.append("target-host-only network requires target_from (and only it may use target_from)")
        if self.network == "egress-allowlist" and not self.egress_allowlist:
            problems.append("egress allowlist required")
        if self.filesystem not in ("none", "read-scoped", "workspace-write", "artifact-write", "deliver-write",
                                   "named-write"):
            problems.append("unknown filesystem class")
        if self.route == "cli" and not self.binaries:
            problems.append("cli capability must name exact binaries")
        if self.retry_safe and self.consequence_class != "read_only":
            problems.append("only read_only capabilities may be retry_safe")
        if not self.target_prefix or self.target_prefix == "*":
            problems.append("bounded target prefix required")
        if not self.strengthens:
            problems.append("Spider-Web rule: capability must declare which control points it strengthens")
        unknown = set(self.strengthens) - set(SUPER_NODES)
        if unknown:
            problems.append(f"unknown super-nodes {sorted(unknown)}")
        if self.consequences:
            probe = self.disclosure(target=self.target_prefix, cost_usd=0.0, expected_outcome="declared")
            problems.extend(consequence_disclosure.shape_problems(probe))
        problems.extend(self.genome().validate())
        return problems

    def disclosure(self, *, target: str, cost_usd: float, expected_outcome: str) -> dict | None:
        """What a person is told before this capability acts outside the institution (policy/disclosure.py), or None
        for an internal one. It comes from the registered manifest, never from the mission or its author. A
        capability that declares nothing is disclosed as permanent. So is one whose declaration only its own builder
        has made: what it says is shown, and until it is part of the reviewed source (BUILTINS, pinned by
        tests/security/consequence-declarations.json) the founder also accepts that nobody else confirmed it."""
        if self.consequence_class not in consequence_disclosure.EXTERNAL_CLASSES:
            return None
        cost = float(cost_usd)
        effects = list(self.consequences.get("effects", []))
        reviewed = BUILTINS.get(self.capability_id)
        if effects and (reviewed is None or reviewed[0].digest() != self.digest()):
            effects.append(UNCONFIRMED)
        return consequence_disclosure.build(
            action=f"{self.description} ({self.capability_id} on {target})", intended_outcome=expected_outcome,
            effects=effects, parties=self.consequences.get("parties", ["not declared"]),
            systems=[target, *self.egress_allowlist],
            resources=[f"at most ${cost:.2f} of the mission's budget" if cost > 0 else "none: it spends no money"],
            information=list(self.data_classes) or ["the parameters shown with this request"],
            controls={"limits": "one run of these exact parameters on this target",
                      "observed_by": "the Gate's receipt and this body's ledger",
                      "stopped_by": "revoke the approval, or pause or stop the body, before it runs; once it is "
                                    "dispatched nothing recalls it"},
            capability=self.capability_id, target=target, consequence_class=self.consequence_class, cost_usd=cost)

    def genome(self) -> CapabilityGenome:
        return CapabilityGenome(
            name=self.capability_id, version=self.version, description=self.description,
            interface={"inputs": self.inputs, "outputs": self.outputs}, contracts=[],
            authority=AuthorityEnvelope(max_consequence_class=self.consequence_class,
                                        budget_ceiling_usd=self.budget_ceiling_usd,
                                        requires_human=self.consequence_class in ("financial", "irreversible")),
            acceptance_tests=list(self.tests) or ["declared-by-builder"],
            failure_modes=["unavailable", "refused", "timeout", "outcome_unknown"],
            recovery_path=self.rollback, cognitive_profiles=list(self.cognitive_profiles),
            cognitive_profile=self.cognitive_profile)

    def digest(self) -> str:
        return "sha256:" + hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()

    def to_dict(self) -> dict:
        value = asdict(self)
        for key, item in value.items():
            if isinstance(item, tuple):
                value[key] = list(item)
        if not value["target_from"]:
            value.pop("target_from")  # absent when unused: every earlier manifest digest is unchanged
        if not value['cognitive_profiles']:
            value.pop('cognitive_profiles')  # preserve historical manifest digests
        if not value["cognitive_profile"]:
            value.pop("cognitive_profile")  # additive profile: legacy manifest digests are preserved
        if not value["consequences"]:
            value.pop("consequences")       # additive: a capability that declares none keeps its digest
        return value

    @classmethod
    def from_dict(cls, value: dict) -> "CapabilityManifest":
        known = set(cls.__dataclass_fields__)
        if set(value) - known:
            raise CapabilityError(f"unknown manifest fields {sorted(set(value) - known)}")
        data = dict(value)
        for key in ("egress_allowlist", "credentials", "binaries", "data_classes", "platforms", "tests",
                    "strengthens", "cognitive_profiles"):
            if key in data:
                data[key] = tuple(data[key])
        return cls(**data)

    def available(self) -> tuple[bool, str]:
        platform = "darwin" if sys.platform == "darwin" else "linux"
        if platform not in self.platforms:
            return False, f"requires {'/'.join(self.platforms)}; this body runs {platform}"
        for binary in self.binaries:
            if not Path(binary).is_absolute() or not os.access(binary, os.X_OK):
                return False, f"binary {binary} not installed or not executable"
        asked_now = AVAILABLE_AT_CALL_TIME.get(self.capability_id)
        return asked_now() if asked_now is not None else (True, "available")


# The interpreter as built-in manifests record it. sys.executable keeps a ".." when Python is started through a
# relative path (``../venv/bin/python``), and the separate-process appraiser, started by that path, sees it
# normalized; a manifest naming it raw then digests differently in the two processes, and an approved delivery
# was REFUTED for "lacking its Gate receipt". Normalized, an already-normalized path is unchanged.
# abspath, not realpath: Python normalizes its own start path the same lexical way, so this is the string the appraiser
# sees; realpath would follow the venv's link and change every digest (independent review of #378, finding 1).
INTERPRETER = os.path.abspath(sys.executable)


# -- secret broker ------------------------------------------------------------------

MAC_KEYCHAIN = "/usr/bin/security"
LINUX_KEYRING = "/usr/bin/secret-tool"     # libsecret's client of the freedesktop Secret Service (GNOME Keyring, KWallet)
HOST_STORE_SECONDS = 10                    # a locked store asks its owner to unlock it; nobody answers a service


def host_store_lookup(service: str, name: str) -> list[str] | None:
    """The read-only lookup of one credential in this host's own credential store, or None where it has none."""
    if sys.platform == "darwin":
        return [MAC_KEYCHAIN, "find-generic-password", "-s", service, "-a", name, "-w"] \
            if Path(MAC_KEYCHAIN).exists() else None
    return [LINUX_KEYRING, "lookup", "service", service, "account", name] if Path(LINUX_KEYRING).exists() else None


class SecretBroker:
    """Resolves named credential handles at call time only.

    Backends: a mode-0600 JSON file inside the body (development), then the host's own store: on macOS the login
    Keychain (``security``), on Linux the desktop session's Secret Service (``secret-tool``). The body only looks up
    there; Alfonso adds and removes the items, on Linux with
    ``secret-tool store --label=GREG service uniimente.greg account <handle>``, which asks for the value. The file
    wins where both hold a handle, and ``greg secret list`` names the file's handles only. A store that is missing,
    locked, silent or has no such item is the credential being unavailable. A worker never receives the vault, only
    a handle it declared.

    ``resolve`` is the one way a value is released to be used. It refuses a handle the caller did not declare, one
    past its expiry, and one bound to hosts the use does not stay inside. ``audit`` (the running body's) receives each
    release and each refusal, without the value, before the value is returned: a use that cannot be recorded is not
    made. ``inspect`` reads a value in place for GREG's own views; it is not a use, and nothing it returns is sent.
    """

    BOUNDS = "_bounds"      # a reserved entry, handle -> {"hosts": [...], "expires_at": iso}; never a handle

    def __init__(self, path: Path, *, keychain_service: str = "uniimente.greg", audit=None):
        self.path, self.keychain_service, self.audit = Path(path), keychain_service, audit

    def _file(self) -> dict:
        if not self.path.exists():
            return {}
        mode = self.path.stat().st_mode & 0o777
        if mode & 0o077:
            raise CapabilityError("secret file must be mode 0600")
        return json.loads(self.path.read_text())

    def _write(self, data: dict) -> None:
        """Replace the file whole: a running body reads it while ``greg secret`` writes, and never sees half of it."""
        fd, staged = tempfile.mkstemp(prefix=".secrets-", dir=self.path.parent)          # created 0600
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(data, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(staged, self.path)
        except BaseException:
            os.unlink(staged)
            raise

    @contextlib.contextmanager
    def _writing(self):
        """One writer at a time, across processes: a login the body refreshes while the founder removes another handle
        would otherwise write back what it read before, and the removed credential with it."""
        fd = os.open(self.path.with_name(self.path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def put(self, name: str, value: str, *, hosts=None, expires_at: str | None = None, expected: str | None = None) -> bool:
        """Store a value. ``hosts`` None keeps the hosts the handle is already bound to (a new key for the same
        service stays bound), an empty list unbinds it. The expiry is the new value's own: none given, none kept.
        ``expected``: store only if this is still the value held (a renewal of a login the founder removed or replaced
        meanwhile is dropped); returns whether it was stored."""
        if name == self.BOUNDS:
            raise CapabilityError(f"{name!r} is reserved")
        if expires_at is not None:
            _expiry(expires_at)                         # an unreadable expiry is refused here, not at the first use
        with self._writing():
            data = self._file()
            if expected is not None and data.get(name) != expected:
                return False
            prior = self._bound(data, name) if hosts is None else {}      # limits that cannot be read are not dropped
            bounds = {n: b for n, b in self._entries(data).items() if n.lower() != name.lower()}
            kept = prior.get("hosts") if hosts is None else sorted({str(h).lower() for h in hosts})
            bound = {**({"hosts": kept} if kept else {}), **({"expires_at": expires_at} if expires_at else {})}
            if bound:
                bounds[name] = bound
            self._write({**data, name: value, **({self.BOUNDS: bounds} if bounds else {})})
            return True

    def _entries(self, data: dict) -> dict:
        """Take the bounds out of ``data`` for a write. Entries that cannot be read stay as they are, still refused."""
        bounds = data.pop(self.BOUNDS, {})
        if not isinstance(bounds, dict):
            raise CapabilityError("the limits in the credential file cannot be read; nothing was changed. Repair or "
                                  f"delete the {self.BOUNDS!r} entry in {self.path}, then store the credentials again")
        return bounds

    def remove(self, name: str, *, use_host_copy: bool = False) -> bool:
        """Withdraw a handle. The host's own store may hold an older copy, which the lookup would fall through to with
        the handle's bounds gone, so the withdrawal is kept until a value is stored again. ``use_host_copy``: the
        founder means that copy to be used from now on."""
        if name == self.BOUNDS:
            return False
        with self._writing():
            data = self._file()
            bounds = self._entries(data)
            stored, prior = data.pop(name, None) is not None, bounds.pop(name, None) or {}
            if use_host_copy:
                changed = stored or "withdrawn" in prior
            else:
                changed = stored or ("withdrawn" not in prior and self._host_copy(name) is not None)
                if changed or "withdrawn" in prior:
                    bounds[name] = {"withdrawn": prior.get("withdrawn") or datetime.now(timezone.utc).isoformat()}
            if changed:
                self._write({**data, **({self.BOUNDS: bounds} if bounds else {})})
            return changed

    def withdrawn(self) -> list[str]:
        """Handles the founder removed and has not stored again: refused even where the host's store has a copy."""
        return sorted(n for n, b in self._file().get(self.BOUNDS, {}).items() if "withdrawn" in b)

    def names(self) -> list[str]:
        return sorted(set(self._file()) - {self.BOUNDS})

    def bounds(self, name: str) -> dict:
        """The hosts a handle is bound to and when it expires, as the founder stored them; empty when unbounded.

        ``greg secret`` writes these, so an entry in any other form is damage or a hand edit. What it meant to say is
        not known, and reading it as "no bounds" would release the value anywhere: it is refused."""
        return self._bound(self._file(), name)

    def _bound(self, data: dict, name: str) -> dict:
        every = data.get(self.BOUNDS, {})
        near = [n for n in every if isinstance(n, str) and n.lower() == name.lower()] if isinstance(every, dict) else []
        if isinstance(every, dict) and not near:
            return {}
        bound = every.get(name) if isinstance(every, dict) else None
        hosts = bound.get("hosts", ["any"]) if isinstance(bound, dict) else None
        if not (near == [name] and bound and not set(bound) - {"hosts", "expires_at", "withdrawn"}
                and isinstance(hosts, list) and hosts and all(isinstance(h, str) and h for h in hosts)):
            raise CapabilityError(f"the limits stored for credential {name!r} cannot be read; it is not used until you "
                                  f"store it again with greg secret set {name} --host <host> (--host any: no limit)")
        if "expires_at" in bound:
            _expiry(bound["expires_at"])
        return dict(bound)

    def usable(self, name: str, *, host_store: bool = False) -> str | None:
        """A digest of the stored value while it may be used, None once it is removed or has expired. A process that
        keeps a value (a model route keeps its key) compares this to see that it must stop using it. The file only,
        unless ``host_store``: that also asks the host's own store, a process each time."""
        data = self._file()
        value, bound = data.get(name), self._bound(data, name)
        expires = bound.get("expires_at")
        if name == self.BOUNDS or "withdrawn" in bound or (expires and _expiry(expires) <= datetime.now(timezone.utc)):
            return None
        if value is None and host_store:
            try:
                value = self.inspect(name)
            except Exception:              # missing, locked or silent: not to be used, and never the store's own words
                return None
        return None if value is None else hashlib.sha256(value.encode()).hexdigest()

    def holds(self, name: str, value: str) -> bool:
        """Whether the founder's store still offers exactly this value: asked before each use of a value kept since an
        earlier release. A store that cannot be read says no."""
        try:
            return self.usable(name, host_store=True) == hashlib.sha256(value.encode()).hexdigest()
        except Exception:
            return False

    def inspect(self, name: str) -> str:
        data = self._file()
        if name in data and name != self.BOUNDS:
            return data[name]
        value = None if "withdrawn" in self._bound(data, name) else self._host_copy(name)
        if value is None:
            raise CapabilityError(f"credential {name!r} unavailable")
        return value

    def _host_copy(self, name: str) -> str | None:
        """The value in the host's own store (host_store_lookup: Keychain or Secret Service), or None."""
        lookup = host_store_lookup(self.keychain_service, name)
        if lookup is not None:
            try:
                proc = subprocess.run(lookup, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                      timeout=HOST_STORE_SECONDS)
            except (subprocess.TimeoutExpired, OSError, UnicodeDecodeError):
                proc = None       # never the exception itself: it can carry what the store had printed
            if proc is not None and proc.returncode == 0 and proc.stdout.rstrip("\n"):
                return proc.stdout.rstrip("\n")
        return None

    def _record(self, outcome: str, name: str, hosts, use: dict | None, why: str | None = None) -> None:
        if self.audit is not None:
            self.audit({"handle": name, "outcome": outcome, "hosts": sorted(hosts) if hosts is not None else None,
                        **{k: v for k, v in (use or {}).items() if v}, **({"why": why} if why else {})})

    def refuse(self, name: str, why: str, *, hosts=None, use: dict | None = None):
        """Refuse a use for a reason the caller knows (a login named for another server), recorded like any other."""
        self._record("refused", name, hosts, use, why)
        raise CapabilityError(why)

    def resolve(self, name: str, *, declared: tuple, hosts=None, use: dict | None = None) -> str:
        """Release a value. ``hosts``: every host this use can reach (empty: none), or None when the caller cannot
        say, which a host-bound handle refuses. ``use``: who asks (capability, mission_id, target), for the record."""
        if name not in declared:
            self.refuse(name, f"credential {name!r} not declared by this capability", hosts=hosts, use=use)
        try:
            bound = self.bounds(name)
        except CapabilityError as exc:
            self.refuse(name, str(exc), hosts=hosts, use=use)
        if "withdrawn" in bound:
            self.refuse(name, f"credential {name!r} was removed at {bound['withdrawn']}; store a new one with "
                              f"greg secret set {name}", hosts=hosts, use=use)
        value = self.inspect(name)                      # nothing stored: nothing was used, so nothing is recorded
        if bound.get("expires_at") and _expiry(bound["expires_at"]) <= datetime.now(timezone.utc):
            self.refuse(name, f"credential {name!r} expired at {bound['expires_at']}; store a new one with "
                              f"greg secret set {name}", hosts=hosts, use=use)
        if bound.get("hosts"):
            outside = None if hosts is None else sorted({str(h).lower() for h in hosts} - set(bound["hosts"]))
            if outside is None or outside:
                self.refuse(name, f"credential {name!r} is bound to {', '.join(bound['hosts'])}; this use reaches "
                                  f"{', '.join(outside) if outside else 'hosts it does not name'}", hosts=hosts, use=use)
        self._record("released", name, hosts, use)
        return value


def _expiry(value: str) -> datetime:
    """An ISO date or time as an instant in UTC. A date alone lasts to the end of that day."""
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            when += timedelta(days=1)
        return when.astimezone(timezone.utc) if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError, OverflowError):       # overflow: the calendar ends on 9999-12-31
        raise CapabilityError(f"{value!r} is not an ISO date or time GREG can use (2027-03-31, 2027-03-31T12:00:00Z)"
                              ) from None


# -- invocation context and adapters ---------------------------------------------

@dataclass(frozen=True)
class InvocationBudgetWindow:
    """Read-only limits projected by AuthorityOffice; this is not a grant."""
    horizon: str
    grant_expires_at: str
    remaining_money_usd: float
    authority_ref: str
    grant_id: str
    grant_digest: str | None = None
    mission_id: str | None = None
    scope_digest: str | None = None
    proposal_id: str | None = None
    witness_id: str | None = None
    dispatch_effect_digest: str | None = None
    latency_ceiling_seconds: float = 30.0
    compute_ceiling_operations: int = 100000


@dataclass
class InvocationContext:
    workspace: Path                    # the only place internal writes may land
    read_roots: tuple[Path, ...]       # filesystem roots this mission may read
    secrets: SecretBroker
    manifest: CapabilityManifest
    deliver_root: Path | None = None   # founder-visible outbox for deliverables (deliver-write only)
    learned: dict | None = None        # held-out-verified presentation policies (greg.improvement); never authority
    journal: object | None = None     # canonical ledger for memory and receipt-bound artifacts
    target: str = ""                   # exact signed target set by the authority office
    artifact_root: Path | None = None  # body-local immutable bytes; receipts remain on the canonical ledger
    mission_id: str = ""
    authority_ref: str = ""
    grant_id: str = ""
    grant_expires_at: str = ""            # the single-action grant's expiry: the end of a worker's lease
    policy_version: str = ""
    stop_check: object | None = None
    capability_registry: object | None = None  # read-only view for consequence-inert solver eligibility
    cognition_model: dict | None = None       # effective founder-selected local model; never a paid fallback
    cognition_budget: InvocationBudgetWindow | None = None
    egress: object | None = None              # #26 relay when the body confines egress; never a grant of hosts
    worker_confinement: str = "required"      # founder's body setting for unconfinable workers; never widened here

    def secret(self, name: str) -> str:
        """A credential this capability declares, for the hosts its manifest lets it reach."""
        return self.secrets.resolve(name, declared=self.manifest.credentials,
                                    hosts=self.manifest.egress_allowlist or None, use=self.credential_use())

    def credential_use(self) -> dict:
        return {"capability": self.manifest.capability_id, "mission_id": self.mission_id, "target": self.target}


def _inside(path: Path, roots) -> Path:
    resolved = path.resolve()
    for root in roots:
        root = Path(root).resolve()
        if resolved == root or root in resolved.parents:
            return resolved
    raise CapabilityError(f"path {path} outside permitted roots")


# A byte-order mark names its encoding; UTF-32's is looked for before UTF-16's, which it begins with.
BYTE_ORDER_MARKS = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF8, "utf-8-sig"),
                    (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))


def faithful_text(data: bytes, *, cut: bool = False) -> tuple[str | None, str]:
    """The text ``data`` holds and the encoding it was read in, or None and why no faithful reading exists.

    Text a predicate judges must be the text the bytes hold. A decode that replaces what it cannot read, or reads
    UTF-16 as UTF-8, turns a phrase that is there into one that looks absent, and ``not_contains`` passes on it
    (§VI-8). The encoding is the one a byte-order mark names, else UTF-8, read strictly; UTF-8 holding NUL is refused
    as well, since UTF-16 or UTF-32 without a mark, or a file that is not text, reads that way. ``cut``: ``data`` is
    the start of a longer stream, so a character the cut split is left out instead of refused."""
    codec = next((name for mark, name in BYTE_ORDER_MARKS if data.startswith(mark)), "utf-8")
    try:
        text = codecs.getincrementaldecoder(codec)().decode(data, final=not cut)
    except UnicodeDecodeError as exc:
        return None, f"not valid {codec.removesuffix('-sig')} at byte {exc.start}"
    if codec in ("utf-8", "utf-8-sig") and "\x00" in text:     # a UTF-8 mark before UTF-16 bytes too (review of #228)
        return None, "holds NUL bytes: UTF-16 or UTF-32 read as UTF-8, or not text"
    return text, codec


def with_text(out: dict, data: bytes, *, cut: bool = False) -> dict:
    """``out`` with the text ``data`` holds and its encoding, or, when it has no faithful reading, with the reason
    instead (``text_unreadable``). Such an output declares itself incomplete and vouches only for the fields it read
    whole (``complete: false``, ``decided``), so no check on its text decides either way (greg.missions.judge)."""
    text, how = faithful_text(data, cut=cut)
    if text is not None:
        return {**out, "text": text, "encoding": how}
    return {**out, "text_unreadable": how, "complete": False, "decided": sorted([*out, "text_unreadable"])}


def bounded_read(path: Path, refusal: str) -> bytes:
    """The bytes of the regular file at ``path``, refused (``refusal``) before more than MAX_READ_BYTES + 1 of them
    are read: by its size when the file states one, by the read itself when it does not (a /proc file states 0)."""
    try:   # a FIFO swapped in never blocks; a link swapped in after the roots were checked is not followed
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise CapabilityError(f"{path.name} became a link after its path was checked") from None
        raise
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):                  # checked on the descriptor, before Python wraps it
        os.close(fd)
        raise CapabilityError(f"{path.name} is not a regular file")
    with open(fd, "rb") as stream:
        if info.st_size > MAX_READ_BYTES:
            raise CapabilityError(refusal)
        data = stream.read(MAX_READ_BYTES + 1)
    if len(data) > MAX_READ_BYTES:
        raise CapabilityError(refusal)
    return data


def _looked_at(path: Path, probe) -> bool:
    """``probe(path)`` (Path.exists, Path.is_dir), or the capability's refusal when GREG cannot look at the path.
    Python 3.13 answers False only for ENOENT, ENOTDIR, EBADF and ELOOP and raises otherwise: a name longer than the
    system allows (errno 36) or a directory the body may not search raised an untyped OSError past the authority
    adapter (review of #322). Such a path is not known to be absent, so it is refused, never reported missing."""
    try:
        return probe(path)
    except OSError as exc:
        raise CapabilityError(f"{str(path)[:120]} cannot be looked at: "
                              f"{os.strerror(exc.errno) if exc.errno else exc}") from None


def fs_read(params, ctx: InvocationContext) -> dict:
    path = _inside(Path(params["path"]), ctx.read_roots + (ctx.workspace,))
    if not _looked_at(path, Path.exists):   # absence is a measurement of the world; a directory or FIFO is a failed read
        return {"path": str(path), "exists": False}
    data = bounded_read(path, "file exceeds read ceiling")
    return with_text({"path": str(path), "exists": True, "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()}, data)


def fs_list(params, ctx: InvocationContext) -> dict:
    path = _inside(Path(params["path"]), ctx.read_roots + (ctx.workspace,))
    if not _looked_at(path, Path.is_dir):
        return {"path": str(path), "exists": False, "entries": []}
    entries = sorted(p.name + ("/" if p.is_dir() else "") for p in path.iterdir())[:1000]
    return {"path": str(path), "entries": entries}


def fs_write(params, ctx: InvocationContext) -> dict:
    """Write one text file in the mission workspace, and only the file the signed target names.

    The founder-signed target (``workspace:<relative path>``) binds the file: a parameter value that
    a typed handoff supplied (greg/pipeline.py, a strategy's ``bind``) can change what is written,
    never where. Without this, a document's text could pick which workspace file is overwritten,
    including the evidence a person's work is measured by (review of 2026-10-14; artifact.materialize
    already binds its path the same way)."""
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    path = _inside(ctx.workspace / params["relative_path"], (ctx.workspace,))
    named = "workspace:" + path.relative_to(Path(ctx.workspace).resolve()).as_posix()
    if ctx.target != named:
        raise CapabilityError(f"write path {named!r} does not match the signed target {ctx.target!r}")
    content = params["content"]
    if not isinstance(content, str) or len(content.encode()) > MAX_READ_BYTES:
        raise CapabilityError("content must be text under the write ceiling")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content)
    temporary.replace(path)
    return {"path": str(path), "sha256": hashlib.sha256(content.encode()).hexdigest()}


def _network_filter():
    """The Kernel's reviewed seccomp filter, loaded into THIS process before any child runs.

    The forked child calls the in-memory function and never imports from disk: an isolated child
    can write files (no filesystem confinement by default), so a filter read from
    tools/offline_test.py at fork time could be replaced by one stage to switch isolation off for
    every later child. None when it cannot be loaded (the child then fails closed)."""
    try:
        module = sys.modules.get("offline_test")
        if module is None:
            sys.path.insert(0, str(KERNEL_ROOT / "tools"))
            import offline_test as module  # type: ignore
        return module.install_filter
    except Exception:
        return None


if sys.platform != "darwin":
    _network_filter()          # load at import, before any isolated child can touch the file


def _no_network_preexec():
    """preexec_fn for callers that need only the network filter: the module already in memory, or
    fail closed. Never an import from disk in the child."""
    try:
        sys.modules["offline_test"].install_filter()
    except Exception:
        os._exit(97)


REFUSALS = {b"F": "filesystem confinement unavailable; command refused",
            b"N": "network isolation unavailable; command refused"}


def _isolating_preexec(install_filter, confine: dict | None, refused_fd: int, *, grants=None, libc=None,
                       scope: int = 0):
    """Fail closed without an exit status: a command's own exit 97 or 98 must never read as a refusal
    (nor a refusal as a command that ran). The child writes why to a close-on-exec pipe only the body
    holds, then raises, so the command never executes and Popen reports the failure to the parent."""
    from greg.isolation import confine_paths      # resolved here, in the parent: the child imports nothing

    from greg.isolation import restrict

    def preexec():
        if confine is not None or grants is not None:
            try:
                if confine is not None:
                    confine_paths(**confine)
                if grants is not None:
                    restrict(grants, libc, scope=scope)   # precomputed in the body: the child only makes syscalls
            except Exception:
                os.write(refused_fd, b"F")         # never run a confined command unconfined
                raise
        try:
            install_filter()
        except Exception:
            os.write(refused_fd, b"N")             # never run an isolated command without isolation
            raise
    return preexec


MACOS_NO_NETWORK = "(version 1)(allow default)(deny network*)"


def run_isolated(argv: list, *, cwd: Path, isolate_network: bool = True, timeout: int = 30,
                 extra_env: dict | None = None, input_bytes: bytes | None = None,
                 confine: dict | None = None, stop_check=None,
                 confine_to: Path | None = None) -> subprocess.CompletedProcess:
    """Run one command with a scrubbed environment and, by default, no network.

    Linux: the Kernel's seccomp filter (tools/offline_test.py, held in memory). macOS: the system
    sandbox-exec profile denying network. No isolation available -> refusal. ``confine``
    (``read``/``read_exec``/``write`` path lists, Linux Landlock) additionally limits the files the
    command can reach; when it cannot be installed the command is refused, never run unconfined.
    ``stop_check`` runs the command supervised (``workers.supervised_run``): founder STOP is polled,
    the process group is killed, and on Linux the child dies with the body; a stop raises
    ``workers.WorkerInterrupted``.

    ``confine_to``: for code GREG runs on a worker's behalf (its patch's tests). On Linux with Landlock
    (ABI >= 3) the command and everything it starts read only the host runtime and write only that
    directory (``greg.isolation.worker_grants``; TMPDIR is a directory inside it), so the patch cannot read
    the Body home into its output or write outside it, as the worker itself cannot. Where Landlock is absent
    it runs as before. The returned process carries ``confinement`` either way.
    """
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(cwd), **(extra_env or {})}
    confinement, grants, libc, scope = None, None, None, 0
    if confine_to is not None:
        # Code GREG runs on a worker's behalf (its patch's tests): confined like the worker itself.
        status = isolation.available()
        if status.get("available"):
            try:
                grants, libc = isolation.worker_grants(confine_to), isolation._libc()
            except isolation.IsolationError as exc:
                raise CapabilityError(f"the command cannot be confined, so it is refused: {exc}") from None
            # A fresh name per run: a fixed one could be planted by the worker (a file, a symlink) and make
            # GREG's own acceptance run fail before the command starts.
            scratch = Path(tempfile.mkdtemp(prefix=".greg-tmp-", dir=confine_to))
            env["TMPDIR"] = str(scratch)
            scope = isolation.signal_scope(status["abi"])   # the patch's code never signals the body (ABI >= 6)
            confinement = {"filesystem": "landlock", "abi": status["abi"],
                           "writable": [str(Path(confine_to).resolve())], "signals": isolation.signals_record(scope)}
        else:
            confinement = {"filesystem": "none",
                           "reason": status.get("reason") or f"Landlock ABI {status.get('abi')} below 3"}
    if confine is not None and sys.platform == "darwin":
        raise CapabilityError("filesystem confinement unavailable on this host; command refused")
    try:
        proc = None
        if isolate_network and sys.platform == "darwin":
            if not Path("/usr/bin/sandbox-exec").exists():
                raise CapabilityError("network isolation unavailable; command refused", failure_class="transient")
            argv = ["/usr/bin/sandbox-exec", "-p", MACOS_NO_NETWORK, *argv]
        elif isolate_network or confine is not None or grants is not None:
            install_filter = _network_filter() if isolate_network else (lambda: None)
            if install_filter is None:
                raise CapabilityError("network isolation unavailable; command refused", failure_class="transient")
            refused_r, refused_w = os.pipe()          # close-on-exec: the command itself never holds it
            try:
                proc = _spawn(argv, cwd=cwd, env=env, timeout=timeout, input_bytes=input_bytes, stop_check=stop_check,
                              preexec=_isolating_preexec(install_filter, confine, refused_w, grants=grants, libc=libc,
                                                         scope=scope),
                              refused=refused_r)
            finally:
                os.close(refused_r)
                os.close(refused_w)
        if proc is None:
            proc = _spawn(argv, cwd=cwd, env=env, timeout=timeout, input_bytes=input_bytes, stop_check=stop_check,
                          preexec=None, refused=None)
    except subprocess.TimeoutExpired as exc:
        exc.confinement = confinement      # a timed-out run still says how it was confined (port of #184 2045e02c)
        raise
    finally:
        if confinement and confinement.get("filesystem") == "landlock":
            shutil.rmtree(env["TMPDIR"], ignore_errors=True)
    proc.confinement = confinement
    return proc


# What the host lacks when it cannot start a process: process slots (EAGAIN from fork), memory (ENOMEM), file
# descriptors for the child's pipes (EMFILE for this process, ENFILE for the system). Each is the host's state at
# that moment, not the command's fault, and a later launch may succeed.
HOST_EXHAUSTED = (errno.EAGAIN, errno.ENOMEM, errno.EMFILE, errno.ENFILE)


def _spawn(argv, *, cwd, env, timeout, input_bytes, stop_check, preexec, refused):
    try:
        return _launch(argv, cwd=cwd, env=env, timeout=timeout, input_bytes=input_bytes, stop_check=stop_check,
                       preexec=preexec)
    except OSError as exc:
        if exc.errno not in HOST_EXHAUSTED:
            raise               # a missing or forbidden executable is the command's, not the host's
        # The host could not start the process: the launcher refuses, typed transient, as it does when isolation
        # is unavailable. Before, the raw OSError reached the caller untyped, and a compiled question whose solver
        # could not be forked read as the Mind declining: NO_STRATEGY asked at once (review of 1c4a758c, N3).
        raise CapabilityError(f"the host could not start the process ({errno.errorcode.get(exc.errno, exc.errno)}): "
                              f"{exc.strerror}", failure_class="transient") from None
    except subprocess.SubprocessError as exc:
        if refused is None or isinstance(exc, subprocess.TimeoutExpired):
            raise
        # The child wrote before raising, and Popen reports a preexec failure only after the child
        # failed, so the byte is already there; the body still holds the write end, so never block.
        os.set_blocking(refused, False)
        try:
            why = os.read(refused, 1)
        except BlockingIOError:
            why = b""
        if why not in REFUSALS:
            raise
        raise CapabilityError(REFUSALS[why], failure_class="transient") from None


def _launch(argv, *, cwd, env, timeout, input_bytes, stop_check, preexec):
    if stop_check is not None:
        from greg.workers import _die_with_body, supervised_run
        isolate = preexec

        def supervised_preexec():
            _die_with_body()
            if isolate is not None:
                isolate()
        proc = supervised_run(argv, input=input_bytes, timeout=timeout, cwd=cwd, env=env,
                              preexec_fn=supervised_preexec, stop_check=stop_check)
    else:
        stdin = {"stdin": subprocess.DEVNULL} if input_bytes is None else {"input": input_bytes}
        proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout,
                              preexec_fn=preexec, **stdin)
    return proc


def run_cli(params, ctx: InvocationContext, *, isolate_network: bool = True, timeout: int = 30) -> dict:
    argv = params["argv"]
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise CapabilityError("argv must be a non-empty list of strings")
    if argv[0] not in ctx.manifest.binaries:
        raise CapabilityError(f"executable {argv[0]} not in this capability's manifest")
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    try:
        proc = run_isolated(argv, cwd=ctx.workspace, isolate_network=isolate_network, timeout=timeout)
    except subprocess.TimeoutExpired:      # a refusal with a cause, never an "uncertain external effect"
        raise CapabilityError(f"{argv[0]} did not finish within {timeout}s", failure_class="transient") from None
    # stdout keeps its first MAX_READ_BYTES and stderr its last 4000 bytes; a field cut or not faithfully readable is
    # left out of ``decided``, so a check on it decides only what more output could not undo, and a cut field names
    # the side it was cut at (``cut_at``), so its text is searched only where the rest cannot change it
    # (greg.missions.judge)
    out, held, cut_at = {"argv": argv, "returncode": proc.returncode}, [], {}
    for name, data, cut in (("stdout", proc.stdout[:MAX_READ_BYTES], len(proc.stdout) > MAX_READ_BYTES),
                            ("stderr", proc.stderr[-4000:], len(proc.stderr) > 4000)):
        if cut and name == "stderr":     # a tail begins mid-character at worst: drop those continuation bytes
            data = data[next((i for i in range(min(4, len(data))) if not 0x80 <= data[i] < 0xC0), 0):]
        text, how = faithful_text(data, cut=cut and name == "stdout")
        out |= {name: text} if text is not None else {f"{name}_unreadable": how}
        held += [name] if cut or text is None else []
        cut_at |= {name: "end" if name == "stdout" else "start"} if cut and text is not None else {}
    if held:
        out |= {"complete": False, "decided": sorted(set(out) - set(held))} | ({"cut_at": cut_at} if cut_at else {})
    return out


READ_ONLY_GIT_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
                     "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
                     "GIT_NO_LAZY_FETCH": "1"}


def read_only_git(repo: Path, *args, home: Path, timeout: int = 20) -> subprocess.CompletedProcess:
    """git for a read-only sensor: nothing a repository's own config names is executed. A planted fsmonitor or hook
    is switched off, and every clean/process filter driver the config defines is blanked (git skips an empty filter
    command), so ``git status`` cannot run code from the repository it reads. Measured 2026-10-15: before this,
    git.inspect on a repository whose local config set core.fsmonitor ran that command."""
    base = ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
    env = {**READ_ONLY_GIT_ENV, "HOME": str(home)}
    drivers = subprocess.run(base + ["-C", str(repo), "config", "--get-regexp", r"^filter\..*\.(clean|process|smudge)$"],
                             capture_output=True, text=True, timeout=timeout, env=env)
    blanks = [a for line in drivers.stdout.splitlines() if line.split(" ", 1)[0]
              for a in ("-c", line.split(" ", 1)[0] + "=")]
    return subprocess.run(base + blanks + ["-C", str(repo), *args], capture_output=True, text=True, timeout=timeout,
                          env=env)


def git_inspect(params, ctx: InvocationContext) -> dict:
    repo = _inside(Path(params["path"]), ctx.read_roots)
    def git(*args):
        return read_only_git(repo, *args, home=ctx.workspace)
    try:
        head, status, log = git("rev-parse", "HEAD"), git("status", "--porcelain"), git("log", "--oneline", "-10")
    except UnicodeDecodeError as exc:   # a commit subject or file name that is not UTF-8: a failed read, not a crash
        raise CapabilityError(f"git output is not valid UTF-8 at byte {exc.start}") from None
    if head.returncode:
        raise CapabilityError("not a git repository")
    return {"path": str(repo), "head": head.stdout.strip(), "dirty": bool(status.stdout.strip()),
            "recent": log.stdout.strip().splitlines()}


def http_get(params, ctx: InvocationContext) -> dict:
    url = params["url"]
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ctx.manifest.egress_allowlist:
        raise CapabilityError(f"egress to {parts.hostname!r} not in allowlist")
    if ctx.egress is not None:
        # #26: the fetch runs in a component with no socket of its own; the body's relay enforces this capability's
        # allowlist again and journals the decision. TLS is verified inside the confined component.
        from foundry.systems.segmentation import SegmentationError, confined_fetch
        ctx.workspace.mkdir(parents=True, exist_ok=True)
        try:
            out = confined_fetch(url, identity=ctx.manifest.capability_id, relay=ctx.egress, cwd=ctx.workspace,
                                 max_bytes=MAX_READ_BYTES)
        except (SegmentationError, PermissionError) as exc:
            raise CapabilityError(f"confined egress refused: {exc}") from None
        status, body, route = out["status"], out["body"], "confined-relay"
        final_url = out.get("final_url", url)
    else:
        request = urllib.request.Request(url, headers={"User-Agent": "uniimente-greg/0.1"})
        try:
            # Every redirect hop is re-checked against this capability's allowlist.
            with egress.open_checked(request, allowlist=ctx.manifest.egress_allowlist, timeout=20) as response:
                body = response.read(MAX_READ_BYTES + 1)
                status = response.status
                final_url = response.geturl()
        except egress.EgressRefused as exc:
            raise CapabilityError(str(exc)) from None
        route = "body-process"
    if len(body) > MAX_READ_BYTES:
        raise CapabilityError("response exceeds read ceiling")
    return with_text({"url": url, "final_url": final_url, "status": status, "sha256": hashlib.sha256(body).hexdigest(),
                      "trust": "untrusted-external-data", "egress": route}, body)


CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
)
HEADLESS_SHELL_CANDIDATES = ("/usr/bin/chrome-headless-shell",)


# The one directory GREG looks in for Playwright's browser builds: the PLAYWRIGHT_BROWSERS_PATH of the images GREG has
# run in. GREG reads neither that variable nor Playwright's default cache (~/.cache/ms-playwright), so on a body
# where Playwright was installed the default way only the system paths above and GREG_CHROMIUM find a browser.
# Playwright keeps one directory per build, ending in the build number. Each build has the dedicated headless shell
# (the binary made for a one-shot headless render; from Chrome 132 the earlier headless mode exists only there) and
# the full browser, each under an OS-named directory whose name has changed between releases (chrome-linux,
# chrome-linux64), so both spellings are matched.
PLAYWRIGHT_BROWSERS = "/opt/pw-browsers"
HEADLESS_SHELLS = "chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"
FULL_BROWSERS = "chromium-*/chrome-linux*/chrome"
RENDER_SECONDS = 45
# A browser that could not render is tried again after this long, so one that was only slow, or was repaired, is
# found again without a restart, and one that cannot render costs its timeout once in that time, not on every call.
RENDER_RETRY_SECONDS = 600.0
# One call starts no further check once its checks have taken this long. A check ends at RENDER_SECONDS, so one call
# judges for less than JUDGING_SECONDS + RENDER_SECONDS (two browsers that never return, at these values), and its
# render after that for at most RENDER_SECONDS. Candidates left over are named in the refusal as not judged, and
# the next call starts with them, because what this call learned is remembered.
JUDGING_SECONDS = 60.0
NO_BROWSER = "no Chrome or Chromium is installed on this body"


def _executable(path: str) -> bool:
    # os.path.isfile answers False on any OSError: a path GREG cannot look at (a name longer than the system allows,
    # a directory the body cannot search) is not an installed browser. Path.is_file raises on those (Python 3.13
    # ignores only ENOENT, ENOTDIR, EBADF and ELOOP), and the OSError left a body's tick (review of #311, M1).
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def playwright_builds(pattern: str) -> list[str]:
    """Playwright-installed binaries matching ``pattern``, the newest build first (by build number, not by text).
    A directory whose name does not end in a plain number is listed after every numbered build."""
    def build(path: str) -> int:
        number = Path(path).relative_to(PLAYWRIGHT_BROWSERS).parts[0].rsplit("-", 1)[-1]
        # ASCII digits only: str.isdigit() alone also accepts characters int() refuses (a superscript two)
        return int(number) if number.isascii() and number.isdigit() else -1
    return sorted(glob.glob(f"{PLAYWRIGHT_BROWSERS}/{pattern}"), key=build, reverse=True)


def chrome_candidates() -> list[str]:
    """Every installed browser GREG may render with, in the order it tries them. Nothing is run here.

    GREG_CHROMIUM, when set, is the founder's choice and the only candidate. It must be the absolute path of an
    executable file; set to anything else it is refused by name, and no other browser is run in its place. Unset
    or empty, GREG chooses: the headless shells first, then an installed Chrome or Chromium, then Playwright's
    full builds."""
    chosen = os.environ.get("GREG_CHROMIUM", "")
    if chosen:
        if not (os.path.isabs(chosen) and _executable(chosen)):
            raise CapabilityError(f"GREG_CHROMIUM is set to {chosen!r}, which is not the absolute path of an "
                                  "executable file; GREG runs the browser that variable names or none (unset it "
                                  "to let GREG choose among the installed browsers)")
        return [chosen]
    found: list[str] = []
    for candidate in (*playwright_builds(HEADLESS_SHELLS), *HEADLESS_SHELL_CANDIDATES, *CHROME_CANDIDATES,
                      *playwright_builds(FULL_BROWSERS)):
        if _executable(candidate) and candidate not in found:
            found.append(candidate)
    return found


def installed_chrome() -> str:
    """The first installed candidate, named without running it; a refusal when there is none."""
    found = chrome_candidates()
    if not found:
        raise CapabilityError(NO_BROWSER)
    return found[0]


def browser_installed() -> tuple[bool, str]:
    """What ``CapabilityManifest.available`` answers for browser.render, asked each time it is called.

    The manifest names no binary: a path fixed when this module was imported can be gone when the capability runs
    (Playwright replaces a build's directory on upgrade), and a path that differs between the body and its
    appraiser's process gives them different manifest digests. So what is installed is looked up here, by the same
    list a render chooses from. Nothing is run: this says a candidate is installed, not that it renders."""
    try:
        return (True, "available") if chrome_candidates() else (False, NO_BROWSER)
    except CapabilityError as exc:
        return False, str(exc)


AVAILABLE_AT_CALL_TIME["browser.render"] = browser_installed


def _headless(binary: str, profile: str) -> list[str]:
    """How every headless run of ``binary`` starts: a render, and the check that this binary can render at all."""
    return [binary, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-extensions", "--disable-background-networking", "--disable-sync",
            "--disable-component-update", "--disable-default-apps", "--mute-audio", "--hide-scrollbars",
            f"--user-data-dir={profile}"]


def _sandboxes_itself() -> bool:
    """Chromium cannot sandbox itself as root on Linux."""
    return not (sys.platform.startswith("linux") and os.geteuid() == 0)


PROFILE_REMOVALS = 5


class _Profile:
    """A fresh browser profile directory, removed afterwards.

    A browser killed at its time limit leaves helper processes that go on writing into the profile (measured with
    Chrome for Testing 153: removing the directory then failed with "Directory not empty", and that error replaced
    the check's own answer). Removal is tried PROFILE_REMOVALS times over a second; if the directory still exists
    it is left behind (seen: helpers that outlived the retries left an empty directory). Failing to remove a
    profile never replaces the result of the run that used it. Only the browser's own process is killed at the
    limit, not its process group; ending the helpers with it is not done here."""

    def __init__(self, prefix: str):
        self.path = tempfile.mkdtemp(prefix=prefix)

    def __enter__(self) -> str:
        return self.path

    def __exit__(self, *exc) -> None:
        for attempt in range(PROFILE_REMOVALS):
            if attempt:
                time.sleep(0.2)
            shutil.rmtree(self.path, ignore_errors=True)
            if not os.path.lexists(self.path):
                return


RENDER_CHECK_TEXT = "greg-renders-42"
# A page with no address: its script writes the text above, so finding it proves the binary started, ran JavaScript
# and wrote the page out. Nothing is fetched to show it.
RENDER_CHECK_PAGE = "data:text/html," + urllib.parse.quote(
    '<title>check</title><p id="out"></p>'
    '<script>document.getElementById("out").textContent = "greg-renders-" + (20 + 22)</script>')
# path -> (the build judged there, when, why it cannot render or None). One entry per path: a build that replaces
# another at the same path replaces what was remembered of it.
_render_judged: dict[str, tuple[tuple, float, str | None]] = {}


def _build(made: os.stat_result) -> tuple:
    """Which build a file is: its size, modification time and change time. A rewrite changes the first two; a file
    replaced by another of the same size with its modification time put back still has a new change time."""
    return (made.st_size, made.st_mtime_ns, made.st_ctime_ns)


def _remembered(binary: str) -> tuple[tuple, tuple | None]:
    """The build now at ``binary`` and what is remembered of it that still holds (None: it must be run to know).

    A build that rendered stays judged; one that did not is judged again after RENDER_RETRY_SECONDS. Raises OSError
    when the file cannot be read."""
    build = _build(os.stat(binary))
    judged = _render_judged.get(binary)
    if judged is not None and judged[0] == build and (
            judged[2] is None or time.monotonic() - judged[1] < RENDER_RETRY_SECONDS):
        return build, judged
    return build, None


def cannot_render(binary: str) -> str | None:
    """None when ``binary`` renders the local page it is given, else why it does not.

    Chrome's full binary does not return from a one-shot headless render on every machine (measured: Chrome for
    Testing 153 in a Linux container never writes the page out, where the headless shell installed beside it takes
    half a second). A browser that is installed is therefore not yet one GREG can render with. Each build is
    judged by running it: the same command line, environment and sandbox rule as an unconfined render, on a page
    that has no address, with every name resolving to nothing and every request sent to a closed port, so the
    check contacts no one.

    The check is a browser process started by the body itself, outside any namespace. Only the unconfined route
    (``ctx.egress is None``) calls it, and its sandbox rule is that route's. A confined-egress body never does."""
    try:
        build, judged = _remembered(binary)
    except OSError as exc:
        return f"cannot be read ({exc.strerror})"
    if judged is not None:
        return judged[2]
    with _Profile("greg-browser-check-") as profile:
        argv = [*_headless(binary, profile), "--host-resolver-rules=MAP * ~NOTFOUND",
                "--proxy-server=http://127.0.0.1:9", "--virtual-time-budget=1000", "--dump-dom", RENDER_CHECK_PAGE]
        if not _sandboxes_itself():
            argv.insert(1, "--no-sandbox")
        try:
            proc = subprocess.run(argv, capture_output=True, timeout=RENDER_SECONDS, cwd=profile,
                                  env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": profile})
        except subprocess.TimeoutExpired:
            why = f"did not finish rendering a local page within {RENDER_SECONDS} seconds"
        except OSError as exc:
            why = f"could not be started ({exc.strerror})"
        else:
            why = None if proc.returncode == 0 and RENDER_CHECK_TEXT.encode() in proc.stdout else (
                "did not render a local page: " + (
                    proc.stderr.decode("utf-8", "replace").strip()[-200:] or (
                        f"exit {proc.returncode}" if proc.returncode else
                        "it wrote another page" if proc.stdout.strip() else "it wrote nothing")))
    _render_judged[binary] = (build, time.monotonic(), why)
    return why


def _must_run_to_judge(binary: str) -> bool:
    try:
        return _remembered(binary)[1] is None
    except OSError:
        return False


def chrome_binary() -> str:
    """The browser an unconfined render uses: the first installed candidate that renders a local page it is given.

    Refuses, naming each candidate and why, when none does: an installed browser that cannot render is not used,
    and no other browser stands in for the founder's own choice (GREG_CHROMIUM). One call judges for a bounded
    time (JUDGING_SECONDS): a candidate it did not get to is named as not judged, and is not called unable to
    render."""
    refused, waiting, started = [], [], time.monotonic()
    candidates = chrome_candidates()
    for candidate in candidates:
        if _must_run_to_judge(candidate) and time.monotonic() - started >= JUDGING_SECONDS:
            waiting.append(Path(candidate).name)
            continue
        why = cannot_render(candidate)
        if why is None:
            return candidate
        refused.append(f"{Path(candidate).name} {why}")
    if not candidates:
        raise CapabilityError(NO_BROWSER)
    raise CapabilityError(
        ("no installed browser renders a page here: " if not waiting else
         "no browser judged so far renders a page here: ") + "; ".join(refused) + (
            f"; not judged in this call, which starts no check after {JUDGING_SECONDS:g} seconds of judging: "
            + ", ".join(waiting) if waiting else ""))


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.title, self._skip, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        self._skip += tag in ("script", "style", "noscript", "template")
        self._in_title = self._in_title or tag == "title"

    def handle_endtag(self, tag):
        self._skip -= tag in ("script", "style", "noscript", "template") and self._skip > 0
        self._in_title = self._in_title and tag != "title"

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip and data.strip():
            self.parts.append(" ".join(data.split()))


def browser_render(params, ctx: InvocationContext) -> dict:
    """Load a page in a real headless browser, run its JavaScript, return what a person would see.

    The signed target must be ``web:<host>`` of this URL (enforced by the authority office via
    ``target_from``), and the browser may resolve ONLY that host: every other name maps to
    NOTFOUND, so page scripts cannot reach third parties. https, or http on loopback only.
    Fresh profile per call, no extensions, no sync, no background networking.
    """
    url = str(params["url"])
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    loopback = host in ("127.0.0.1", "localhost", "::1")
    authority = f"{host}:{parts.port or (443 if parts.scheme == 'https' else 80)}"
    if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
        raise CapabilityError("browser.render loads https pages (http only on this machine's loopback)")
    # Unconfined, the browser is one that has rendered a local page here (chrome_binary runs that check in the
    # body's own process tree). Behind the relay nothing is judged: the check would be a browser started outside the
    # namespace the confined route exists to keep it in, under a sandbox rule that is not the confined render's. The
    # first installed candidate is handed to the namespace, and a browser that cannot render there is refused by
    # that render itself, as before the check existed.
    binary = chrome_binary() if ctx.egress is None else installed_chrome()
    with _Profile("greg-browser-") as profile:
        common = _headless(binary, profile)
        if ctx.egress is None:
            argv = [*common, f"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE {host}",
                    # Every request goes to a dead proxy except the exact target origin, so page scripts
                    # cannot reach third parties even by IP literal (implicit loopback bypass removed).
                    "--proxy-server=http://127.0.0.1:9", f"--proxy-bypass-list=<-loopback>;{authority}",
                    "--virtual-time-budget=5000", "--dump-dom", url]
        else:
            # #26: the browser runs in a network namespace whose only way out is the body relay, allowlisted for the
            # signed target alone; every request, the target's included, is decided there and journaled.
            # The door is the namespace's own loopback; nothing else exists there to resolve or reach.
            argv = [*common, "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--proxy-server={door}",
                    "--proxy-bypass-list=<-loopback>", "--virtual-time-budget=5000", "--dump-dom", url]
        sandboxed = _sandboxes_itself() and ctx.egress is None
        if not sandboxed:
            argv.insert(1, "--no-sandbox")  # Chromium cannot sandbox itself as root on Linux, nor nest its own
            #                                  user namespace inside GREG's; reported below
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": profile}
        try:
            if ctx.egress is None:
                try:
                    proc = subprocess.run(argv, capture_output=True, timeout=RENDER_SECONDS, env=env, cwd=profile)
                except OSError as exc:
                    _render_judged.pop(binary, None)        # it passed its check and is gone or broken now
                    raise CapabilityError(f"browser could not be started ({exc.strerror})") from exc
                route = f"only {authority} reachable"
            else:
                proc = _render_behind_relay(argv, ctx.egress, host, int(authority.rsplit(":", 1)[1]), loopback,
                                            Path(profile), env)
                route = f"relay: only {authority}, every request journaled"
        except subprocess.TimeoutExpired as exc:
            # What was remembered of this binary is the file the candidate path names, which may be a wrapper script
            # around the real browser. A render that never returned is evidence against a remembered success, so
            # the next call judges the binary again (and passes over it if it no longer renders). The limit is the
            # host's, not a reading of the page: typed transient, so a mission's check that renders waits for a
            # re-observation rather than recording a measured failure (review of #311, M2).
            _render_judged.pop(binary, None)
            raise CapabilityError(f"browser did not finish rendering within {RENDER_SECONDS} seconds",
                                  failure_class="transient") from exc
    if proc.returncode or not proc.stdout.strip():
        raise CapabilityError("browser could not render the page: " + proc.stderr.decode("utf-8", "replace")[-300:])
    dom_cut = len(proc.stdout) > MAX_READ_BYTES * 4
    out = {"url": url, "dom_sha256": hashlib.sha256(proc.stdout).hexdigest(), "dom_bytes": len(proc.stdout),
           "browser": Path(binary).name, "os_sandboxed": sandboxed, "egress": route, "trust": "untrusted-external-data"}
    dom, how = faithful_text(proc.stdout[:MAX_READ_BYTES * 4], cut=dom_cut)
    if dom is None:
        return {**out, "text_unreadable": how, "complete": False, "decided": sorted([*out, "text_unreadable"])}
    parser = _VisibleText()
    parser.feed(dom)
    text, title = "\n".join(parser.parts), parser.title.strip()
    out |= {"title": title[:300], "text": text[:MAX_READ_BYTES]}
    # a page cut by the DOM limit, or text or title cut by their own, is kept as its start: a check on what was cut
    # decides only what more of the page could not undo (greg.missions.judge)
    held = [name for name, whole in (("text", len(text) <= MAX_READ_BYTES), ("title", len(title) <= 300))
            if dom_cut or not whole]
    return out | ({"complete": False, "decided": sorted(set(out) - set(held)), "cut_at": dict.fromkeys(held, "end")}
                  if held else {})


def _render_behind_relay(argv, relay, host: str, port: int, loopback: bool, profile: Path, env: dict):
    """Run the browser in a bubblewrap network namespace behind a door to a relay allowlisted for the target alone.
    The per-call relay shares the body relay's journal and mandated proxy; without namespaces nothing runs."""
    from foundry.systems.relay_door import Door, door_argv, namespace_argv
    from foundry.systems.segmentation import Relay
    from greg.worker_isolation import WorkerIsolationError, _backend
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        # Isolation this host cannot provide is the host's (as run_isolated types it), not a failed render.
        raise CapabilityError(f"confined egress needs bubblewrap network namespaces here: {exc}",
                              failure_class="transient") from None
    scoped = Relay({"browser.render": {"allow": [[host, port]], "external": not loopback}}, relay.journal,
                   connect=relay.connect, proxy=relay.proxy)
    with Door(scoped, "browser.render") as door:
        namespace = namespace_argv(writable=[profile], readonly=[str(Path(argv[0]).resolve().parent)], chdir=profile)
        return subprocess.run(namespace + door_argv(sys.executable, door.fd, argv), pass_fds=[door.fd],
                              capture_output=True, timeout=RENDER_SECONDS, env=env)


def mac_notify(params, ctx: InvocationContext) -> dict:
    text, title = str(params["text"])[:200], str(params.get("title", "GREG"))[:60]
    script = f"display notification {json.dumps(text)} with title {json.dumps(title)}"
    proc = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=10)
    if proc.returncode:
        raise CapabilityError("osascript failed: " + proc.stderr[-300:])
    return {"delivered": True}


def mac_screenshot(params, ctx: InvocationContext) -> dict:
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    out = _inside(ctx.workspace / params.get("name", "screen.png"), (ctx.workspace,))
    proc = subprocess.run(["/usr/sbin/screencapture", "-x", str(out)], capture_output=True, timeout=20)
    if proc.returncode or not out.exists():
        raise CapabilityError("screencapture failed; Screen Recording permission may be missing")
    return {"path": str(out), "sha256": hashlib.sha256(out.read_bytes()).hexdigest()}


def mac_frontmost_app(params, ctx: InvocationContext) -> dict:
    script = 'tell application "System Events" to get name of first application process whose frontmost is true'
    proc = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=10)
    if proc.returncode:
        raise CapabilityError("Accessibility/Automation permission missing: " + proc.stderr[-300:])
    return {"frontmost": proc.stdout.strip()}


def repo_pin_audit(params, ctx: InvocationContext) -> dict:
    """Read-only contract-consistency audit of real local repositories.

    Metabolized from #101 (egregore/repository_audit.py): the exact-object Git
    reads and the semantic derive() are reused unchanged; the fixed 60-second
    proof mission around them is not. Observes each repository's cached
    origin/main itself, so it can run every night without a pre-known commit.
    """
    repositories, report = _repo_report(params, ctx, profile=None)
    return {"compatible": report["compatible"], "rows": report["rows"],
            "commits": {r["role"]: r["commit"] for r in repositories},
            "drift": [r for r in report["rows"] if not r["matches"]], "source_scope": report["source_scope"]}


def _repo_report(params, ctx: InvocationContext, *, profile):
    from egregore.repository_audit import capture, derive, git_read
    repositories = []
    for repo in params["repositories"]:
        path = _inside(Path(repo["path"]), ctx.read_roots)
        commit = git_read(str(path), "rev-parse", "refs/remotes/origin/main").decode().strip()
        repositories.append({"role": repo["role"], "path": str(path), "commit": commit})
    sources = capture(repositories, profile) if profile else capture(repositories)
    return repositories, derive(sources, params["expected_pin"], params["expected_version"], profile)


def repo_integration_audit(params, ctx: InvocationContext) -> dict:
    """Bounded static integration findings across the organs (read-only).

    Ported from PR #112 (repository_audit integration-v1 profile): exact Git
    blobs of the boundary files plus the Gate/runtime/reflection/bridge sources,
    AST-level checks such as "resume accepts a hash without the Gate". Findings
    are evidence for the founder's morning brief, never authority.
    """
    repositories, report = _repo_report(params, ctx, profile="integration-v1")
    findings = [{k: f[k] for k in ("id", "kind", "summary", "next_action")} | {
        "evidence": {k: f["evidence"].get(k) for k in ("role", "commit", "file", "blob", "line") if k in f["evidence"]}}
        for f in report["findings"]]
    return {"compatible": report["compatible"], "commits": {r["role"]: r["commit"] for r in repositories},
            "finding_ids": sorted(f["id"] for f in findings), "count": len(findings), "findings": findings,
            "authority_findings": sorted(f["id"] for f in findings if f["kind"] == "authority"),
            "coverage": report["coverage"], "limits": report["limits"]}


STRENGTHENS = {
    "foundry.query": ("proof", "routing", "compounding"),
    "foundry.apply": ("proof", "settlement", "compounding", "capability_formation"),
    "fs.read": ("proof",), "fs.list": ("proof",), "fs.search": ("proof",), "fs.write": ("settlement",),
    "git.inspect": ("proof",), "http.get": ("proof", "capability_formation"),
    "mac.notify": ("settlement", "eligibility"), "mac.screenshot": ("proof",),
    "mac.frontmost_app": ("proof", "routing"), "repo.pin_audit": ("proof", "eligibility", "reliability"),
    "github.pulls": ("proof", "routing"), "brief.freshness": ("proof", "settlement"),
    "brief.engineering": ("settlement", "proof", "routing"),
    "repo.integration_audit": ("proof", "eligibility", "reliability"),
    "browser.render": ("proof", "capability_formation"),
    "memory.precedents": ("proof", "routing", "compounding"),
    "artifact.store": ("proof", "reliability", "compounding"),
    "artifact.inspect": ("proof", "reliability"),
    "artifact.materialize": ("proof", "reliability", "compounding"),
    "venture.assess": ("proof", "routing", "settlement", "compounding"),
    "venture.status": ("proof",),
    "organs.exchange": ("routing", "proof", "eligibility", "settlement"),
    "organs.exchange_status": ("proof",),
    "business.reconcile": ("proof", "settlement"),
    "market.settle": ("settlement", "proof"),
    "market.settlement": ("proof", "settlement"),
    "market.view": ("proof", "routing", "eligibility"),
    "worker.commission": ("capability_formation", "routing", "settlement", "compounding"),
    "worker.appraise": ("proof", "eligibility", "reliability"),
    "worker.team": ("capability_formation", "routing", "settlement", "compounding"),
    "browser.session": ("proof", "capability_formation", "settlement"),
    "browser.trace": ("proof",),
    "daleobanks.verify": ("proof", "eligibility"),
    "daleobanks.publish": ("settlement", "routing"),
    "daleobanks.outcome": ("proof", "settlement"),
    "institution.survey": ("routing", "eligibility", "proof"),
    "institution.compose": ("capability_formation", "routing", "compounding"),
    "institution.dossier": ("settlement", "routing", "compounding"),
    "institution.appraise": ("proof", "reliability"),
    "organ.exchange": ("proof", "routing", "eligibility"),
    "organ.status": ("proof", "reliability"),
    "mcp.call": ("capability_formation", "routing", "proof"),
    "mcp.act": ("capability_formation", "routing", "settlement"),
}


def _lazy(module: str, name: str):
    """Adapter defined in another greg module (imported on first call, avoiding cycles)."""
    def adapter(params, ctx):
        import importlib
        return getattr(importlib.import_module(module), name)(params, ctx)
    adapter.__name__ = name
    return adapter


def _builtin(capability_id, function, description, route, consequence, target_prefix, inputs, outputs, **kw):
    kw.setdefault("strengthens", STRENGTHENS[capability_id])
    kw.setdefault("provenance", {"source": "uniimente-kernel/greg/capabilities.py"})
    kw.setdefault("tests", (f"tests/unit/test_greg_capabilities.py::{capability_id}",))
    return CapabilityManifest(capability_id=capability_id, version="1.0.0", provider="greg-builtin",
                              function=function, description=description, route=route,
                              consequence_class=consequence, inputs=inputs, outputs=outputs,
                              target_prefix=target_prefix, **kw)


BUILTINS: dict[str, tuple[CapabilityManifest, object]] = {
    "artifact.store": (_builtin("artifact.store", "artifact.store",
                                 "Retain one scoped file by SHA-256 for later missions", "api",
                                 "internal_write", "artifact:", {"namespace": "str", "path": "str"},
                                 {"namespace": "str", "address": "str", "bytes": "int", "created": "bool"},
                                 filesystem="artifact-write", tests=("tests/unit/test_greg_artifacts.py",),
                                 provenance={"source": "uniimente-kernel/greg/artifacts.py",
                                             "mechanism_from": "greg/genesis.py built-source store"}),
                       _lazy("greg.artifacts", "store")),
    "artifact.inspect": (_builtin("artifact.inspect", "artifact.inspect",
                                   "Rehash a retained artifact with namespace receipt", "api", "read_only",
                                   "artifact:", {"namespace": "str", "address": "str"},
                                   {"present": "bool", "address": "str", "import_receipt": "str?"},
                                   retry_safe=True, tests=("tests/unit/test_greg_artifacts.py",),
                                   provenance={"source": "uniimente-kernel/greg/artifacts.py"}),
                         _lazy("greg.artifacts", "inspect")),
    "artifact.materialize": (_builtin("artifact.materialize", "artifact.materialize",
                                       "Restore receipt-bound bytes to the mission workspace", "api",
                                       "internal_write", "workspace:",
                                       {"namespace": "str", "address": "str", "relative_path": "str"},
                                       {"path": "str", "address": "str", "created": "bool"},
                                       filesystem="workspace-write", tests=("tests/unit/test_greg_artifacts.py",),
                                       provenance={"source": "uniimente-kernel/greg/artifacts.py"}),
                             _lazy("greg.artifacts", "materialize")),
    "memory.precedents": (_builtin("memory.precedents", "memory.precedents",
                                   "Retrieve bounded action precedents and separately appraised missions",
                                   "api", "read_only", "memory:", {"capability": "str"},
                                   {"capability": "str", "action_evidence": "dict",
                                    "locally_appraised_missions": "list", "limitations": "str"},
                                   retry_safe=True,
                                   provenance={"source": "uniimente-kernel/greg/precedents.py",
                                               "mechanism_from": "memory/causal.py; greg/sop.py"}),
                           _lazy("greg.precedents", "precedents")),
    "fs.read": (_builtin("fs.read", "filesystem.read", "Read one file inside permitted roots", "api",
                         "read_only", "fs:", {"path": "str"},
                         {"path": "str", "exists": "bool", "bytes": "int", "sha256": "str", "text": "str",
                          "encoding": "str"},
                         filesystem="read-scoped", retry_safe=True), fs_read),
    "fs.search": (_builtin("fs.search", "filesystem.search",
                           "Answer phrases over one whole file of any size, streamed in bounded memory", "api",
                           "read_only", "fs:", {"path": "str", "phrases": "list", "whitespace": "str?",
                                                "max_bytes": "int?", "max_seconds": "float?"},
                           {"path": "str", "exists": "bool", "size": "int", "bytes_read": "int", "read_sha256": "str",
                            "complete": "bool", "queries": "list"},
                           filesystem="read-scoped", retry_safe=True, tests=("tests/unit/test_greg_text_query.py",),
                           provenance={"source": "uniimente-kernel/greg/textquery.py",
                                       "mechanism_from": "#201 document.text phrase, generalized and streamed"}),
                  _lazy("greg.textquery", "fs_search")),
    "fs.list": (_builtin("fs.list", "filesystem.list", "List one directory inside permitted roots", "api",
                         "read_only", "fs:", {"path": "str"}, {"path": "str", "exists": "bool", "entries": "list"},
                         filesystem="read-scoped", retry_safe=True), fs_list),
    "fs.write": (_builtin("fs.write", "filesystem.write", "Write one text file inside the mission workspace",
                          "api", "internal_write", "workspace:", {"relative_path": "str", "content": "str"},
                          {"path": "str", "sha256": "str"}, filesystem="workspace-write"), fs_write),
    "git.inspect": (_builtin("git.inspect", "repository.inspect", "Read HEAD, dirtiness and recent log", "cli",
                             "read_only", "fs:", {"path": "str"},
                             {"path": "str", "head": "str", "dirty": "bool", "recent": "list[str]"},
                             filesystem="read-scoped",
                             binaries=tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",),
                             retry_safe=True), git_inspect),
    "http.get": (_builtin("http.get", "web.fetch", "HTTPS GET from an explicit egress allowlist", "api",
                          "read_only", "https:", {"url": "str"},
                          {"url": "str", "final_url": "str", "status": "int", "sha256": "str", "text": "str",
                           "encoding": "str", "egress": "str", "trust": "str"},
                          network="egress-allowlist", egress_allowlist=("example.com",),
                          data_classes=("public_web",), retry_safe=True), http_get),
    "browser.render": (_builtin("browser.render", "web.render",
                                "Render a page in a real headless browser (JavaScript executed) and read it",
                                "browser", "read_only", "web:", {"url": "str"},
                                {"title": "str", "text": "str", "dom_sha256": "str"},
                                network="target-host-only", data_classes=("public_web",), retry_safe=True,
                                # no ``binaries``: the browser is chosen when a render runs (chrome_candidates),
                                # and ``available`` asks browser_installed() then, so the manifest and its digest
                                # are the same in every process on every machine, whatever is installed
                                target_from="url",
                                provenance={"source": "uniimente-kernel/greg/capabilities.py",
                                            "mechanism_from": "installed Chrome/Chromium --headless --dump-dom",
                                            "binary": "chosen at call time: GREG_CHROMIUM, else the first "
                                                      "installed candidate (greg.capabilities.chrome_candidates)"}),
                       browser_render),
    "mac.notify": (_builtin("mac.notify", "founder.notify", "Local macOS notification to the founder",
                            "os_automation", "internal_write", "founder:", {"text": "str", "title": "str?"}, {"delivered": "bool"},
                            binaries=("/usr/bin/osascript",), platforms=("darwin",)), mac_notify),
    "mac.screenshot": (_builtin("mac.screenshot", "screen.capture", "Capture the screen into the workspace",
                                "visual", "read_only", "screen:", {"name": "str?"}, {"path": "str", "sha256": "str"},
                                binaries=("/usr/sbin/screencapture",), platforms=("darwin",),
                                data_classes=("screen_content",)), mac_screenshot),
    "mac.frontmost_app": (_builtin("mac.frontmost_app", "desktop.observe", "Name the frontmost application",
                                   "os_automation", "read_only", "desktop:", {"none": "no parameters"}, {"frontmost": "str"},
                                   binaries=("/usr/bin/osascript",), platforms=("darwin",),
                                   retry_safe=True), mac_frontmost_app),
    "repo.pin_audit": (_builtin("repo.pin_audit", "repository.contract_audit",
                                "Verify organs pin the same Kernel boundary package (real Git objects, read-only)",
                                "cli", "read_only", "repo:",
                                {"repositories": "list[{role,path}]", "expected_pin": "sha",
                                 "expected_version": "str"},
                                {"compatible": "bool", "rows": "list", "commits": "dict", "drift": "list",
                                 "source_scope": "str"},
                                filesystem="read-scoped", retry_safe=True,
                                binaries=tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",),
                                provenance={"source": "uniimente-kernel/greg/capabilities.py",
                                            "mechanism_from": "PR #101 egregore/repository_audit.py (capture, derive)"}),
                       repo_pin_audit),
    "github.pulls": (_builtin("github.pulls", "code_hosting.pull_requests",
                              "Open pull requests and their check runs from the GitHub REST API (read-only)",
                              "api", "read_only", "github:", {"github": "list[owner/name]"},
                              {"repos": "dict", "api_calls": "int", "rate_limited": "bool", "authenticated": "bool"},
                              network="egress-allowlist",
                              egress_allowlist=("api.github.com",), credentials=("github_token",),
                              data_classes=("public_web", "repository_metadata"), retry_safe=True),
                     _lazy("greg.briefs", "github_pulls")),
    "brief.freshness": (_builtin("brief.freshness", "delivery.freshness",
                                 "Age of the newest delivered brief of one kind", "api", "read_only", "deliver:",
                                 {"kind": "str?"}, {"kind": "str", "count": "int", "latest": "str|null",
                                                   "age_hours": "float|null", "sha256": "str"},
                                 filesystem="read-scoped", retry_safe=True),
                        _lazy("greg.briefs", "brief_freshness")),
    "brief.engineering": (_builtin("brief.engineering", "report.engineering_brief",
                                   "Read local Git and GitHub pull requests, render the engineering brief, "
                                   "deliver it as one new file for the founder", "api", "internal_write",
                                   "deliver:", {"local": "list[{name,path}]", "github": "list[owner/name]",
                                                "stale_days": "int?"},
                                   {"path": "str", "sha256": "str", "bytes": "int", "inputs": "dict",
                                    "inputs_digest": "str", "attention": "int"},
                                   network="egress-allowlist", egress_allowlist=("api.github.com",),
                                   filesystem="deliver-write", credentials=("github_token",),
                                   data_classes=("public_web", "repository_metadata"),
                                   provenance={"source": "uniimente-kernel/greg/briefs.py",
                                               "mechanism_from": "#112 source-bound morning brief; "
                                                                 "#101 exact Git reads"}),
                          _lazy("greg.briefs", "engineering_brief")),
    "repo.integration_audit": (_builtin("repo.integration_audit", "repository.integration_audit",
                                        "Static integration findings across Kernel/DALEOBANKS/WMI (exact Git blobs, read-only)",
                                        "cli", "read_only", "repo:",
                                        {"repositories": "list[{role,path}]", "expected_pin": "sha",
                                         "expected_version": "str"},
                                        {"finding_ids": "list[str]", "count": "int", "findings": "list"},
                                        filesystem="read-scoped", retry_safe=True,
                                        binaries=tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",),
                                        provenance={"source": "uniimente-kernel/greg/capabilities.py",
                                                    "mechanism_from": "PR #112 egregore/repository_audit.py integration-v1"}),
                               repo_integration_audit),
    "venture.assess": (_builtin("venture.assess", "venture.assessment",
                                "Run RailScout (source-bound evidence) and the WealthMachine venture engine on one "
                                "signal manifest; deliver one decision memo whose verdict may not outrun the "
                                "evidence", "cli", "internal_write", "deliver:",
                                {"railscout_root": "path", "wmi_root": "path", "manifest": "path",
                                 "source_root": "path", "cognition": "dict?"},
                                {"path": "str", "sha256": "str", "verdict": "str", "railscout_status": "str",
                                 "engine_verdict": "str", "inputs": "dict", "inputs_digest": "str"},
                                filesystem="deliver-write", binaries=(INTERPRETER,),
                                data_classes=("project_sources",),
                                provenance={"source": "uniimente-kernel/greg/ventures.py",
                                            "mechanism_from": "RailScout railscout/appraise.py; WMI "
                                                              "src/services/opportunity_intake.py; kernel "
                                                              "adapters/daleobanks_opportunity + "
                                                              "wealthmachine_assessment (Bridge A)"}),
                       _lazy("greg.ventures", "assess")),
    "business.reconcile": (_builtin("business.reconcile", "business.reconcile",
                                    "Match exactly one exported statement row to a signed price, currency and "
                                    "case reference (to the cent; ambiguous or near matches never count)", "api",
                                    "read_only", "fs:", {"path": "str", "amount": "number", "currency": "str",
                                                         "reference": "str", "columns": "dict?",
                                                         "minor_units": "bool?"},
                                    {"matched": "bool", "matches": "int", "rows_read": "int", "row": "int?",
                                     "sha256": "str?", "detail": "str"},
                                    filesystem="read-scoped", retry_safe=True,
                                    tests=("tests/unit/test_greg_business_case.py",),
                                    provenance={"source": "uniimente-kernel/greg/business_loop.py",
                                                "mechanism_from": "business/commercial_loop.py stage order; "
                                                                  "beancount/hledger exact single-posting "
                                                                  "matching (DISCOVER, no code copied)"}),
                           _lazy("greg.business_loop", "reconcile")),
    "market.settle": (_builtin("market.settle", "business.settle_match",
                               "Charge one verified #37 match on the #38 rail inside this Gate's dispatch, at exactly "
                               "the founder-approved case and amount, and book the supplier payable and market take "
                               "(loopback test-mode emulator only: synthetic money)", "api", "financial", "buyer:",
                               {"case_id": "str", "amount_cents": "int", "base": "str"},
                               {"case_id": "str", "status": "str", "intent": "str?", "money": "str",
                                "livemode": "bool", "synthetic": "bool", "supplier_payable_cents": "int?",
                                "take_cents": "int?"},
                               network="egress-allowlist", egress_allowlist=("127.0.0.1",),
                               filesystem="workspace-write",
                               consequences={"parties": ["none: the buyer and the money are synthetic"], "effects": [
                                   {"effect": "A test charge is made on the loopback emulator and booked. No real "
                                              "money moves.", "reversibility": "reversible",
                                    "correction": "discard the emulator and the test books"}]},
                               tests=("tests/integration/test_mission_g_business_loop.py",
                                      "tests/unit/test_greg_market_settlement.py"),
                               provenance={"source": "uniimente-kernel/greg/market_settlement.py",
                                           "mechanism_from": "foundry/systems/marketplace.py settle (#37) and "
                                                             "payments.py Rail (#38, official Stripe SDK)"}),
                      _lazy("greg.market_settlement", "settle")),
    "market.settlement": (_builtin("market.settlement", "business.settlement_status",
                                   "Re-read settled charges, the rail's books and the processor's word on each intent",
                                   "api", "read_only", "settlement:", {"base": "str"},
                                   {"charges": "dict", "charged": "int", "books": "dict", "processor": "dict",
                                    "reconciled": "bool", "synthetic": "bool"},
                                   network="egress-allowlist", egress_allowlist=("127.0.0.1",),
                                   filesystem="read-scoped", retry_safe=True,
                                   tests=("tests/integration/test_mission_g_business_loop.py",
                                          "tests/unit/test_greg_market_settlement.py"),
                                   provenance={"source": "uniimente-kernel/greg/market_settlement.py"}),
                          _lazy("greg.market_settlement", "status")),
    "market.view": (_builtin("market.view", "business.market_view",
                             "Read the #37 market keyed by id (requests, sealed or revealed bids, matches, party "
                             "labels) only in a state this mission's receipted foundry.apply calls admit",
                             "api", "read_only", "market:", {"system": "int"}, {"parties": "dict", "requests": "dict", "bids": "dict",
                                                                 "matches": "dict", "records": "int"},
                             filesystem="read-scoped", retry_safe=True,
                             tests=("tests/integration/test_mission_g_business_loop.py",
                                    "tests/unit/test_greg_market_settlement.py"),
                             provenance={"source": "uniimente-kernel/greg/market_settlement.py",
                                         "mechanism_from": "foundry/systems/marketplace.py view (#37); "
                                                           "greg/foundry_bridge.py canonical-state rule"}),
                    _lazy("greg.market_settlement", "view")),
    "venture.status": (_builtin("venture.status", "venture.assessment_status",
                                "Has a decision memo been delivered for this signal manifest, and with what "
                                "binding verdict", "api", "read_only", "deliver:", {"manifest": "path"},
                                {"assessed": "bool", "verdict": "str|null", "path": "str|null",
                                 "manifest_sha256": "str"}, filesystem="read-scoped", retry_safe=True),
                       _lazy("greg.ventures", "status")),
    "organs.exchange": (_builtin("organs.exchange", "organs.authenticated_exchange",
                                 "DALEOBANKS turns one signal into a signed wire OpportunityPacket; GREG carries it to "
                                 "WealthMachine, which verifies, assesses and signs back; DALEOBANKS verifies and "
                                 "records; one memo whose verdict may not outrun the evidence", "cli",
                                 "internal_write", "deliver:",
                                 {"daleobanks_root": "path", "wmi_root": "path", "signal": "path",
                                  "legal_principal": "str?"},
                                 {"path": "str", "sha256": "str", "verdict": "str", "engine_verdict": "str",
                                  "packet_id": "str", "inputs": "dict", "inputs_digest": "str", "legs_verified": "dict"},
                                 filesystem="deliver-write", binaries=(INTERPRETER,),
                                 data_classes=("project_sources",),
                                 provenance={"source": "uniimente-kernel/greg/organ_exchange.py",
                                             "mechanism_from": "DALEOBANKS services/context_packet + venture_protocol + "
                                                               "bridge_security; WMI src/services/opportunity_intake; "
                                                               "kernel adapters/bridge_transport (HMAC v2) and "
                                                               "events/bridge_state (Bridge A, two organ processes)"}),
                        _lazy("greg.organ_exchange", "exchange")),
    "organs.exchange_status": (_builtin("organs.exchange_status", "organs.exchange_status",
                                        "Has a memo been delivered for this signal, and with what binding verdict",
                                        "api", "read_only", "deliver:", {"signal": "path"},
                                        {"exchanged": "bool", "verdict": "str|null", "path": "str|null",
                                         "signal_sha256": "str"}, filesystem="read-scoped", retry_safe=True),
                               _lazy("greg.organ_exchange", "status")),
    "foundry.query": (_builtin("foundry.query", "foundry.system_query",
                               "Read-only operation of an implemented Foundry system (search, graph, reputation, "
                               "model check, verify, history, trial balance)", "internal", "read_only", "foundry:",
                               {"system": "int", "op": "str", "args": "dict?"}, {"system": "int", "op": "str", "result": "dict"},
                               filesystem="read-scoped", retry_safe=True,
                               provenance={"source": "uniimente-kernel/foundry/systems",
                                           "mechanism_from": "Foundry arsenal (55-system mandate)"}),
                      _lazy("greg.foundry_bridge", "query")),
    "foundry.apply": (_builtin("foundry.apply", "foundry.system_apply",
                               "Write operation of an implemented Foundry system inside the mission workspace "
                               "(store, commit, post, record)", "internal", "internal_write", "foundry:",
                               {"system": "int", "op": "str", "args": "dict?"}, {"system": "int", "op": "str", "result": "dict"},
                               filesystem="workspace-write",
                               provenance={"source": "uniimente-kernel/foundry/systems",
                                           "mechanism_from": "Foundry arsenal (55-system mandate)"}),
                      _lazy("greg.foundry_bridge", "apply")),
    # -- execution fabric: GREG's hands (workers, computer use, DALEOBANKS work surface) -------
    "worker.commission": (_builtin("worker.commission", "work.commission",
                                   "Commission one bounded WorkOrder to a real tool-using worker (coding or "
                                   "document) in a private workspace; GREG collects diff, tests and evidence",
                                   "cli", "internal_write", "work:",
                                   {"order": "str", "mode": "str?", "objective": "str", "repo": "path?",
                                    "base": "str?", "inputs": "list[path]?", "acceptance": "dict",
                                    "allowed_paths": "list[glob]", "provider": "str?", "max_budget_usd": "float",
                                    "timeout_seconds": "int?", "context": "str?"},
                                   {"status": "str", "branch": "str?", "commit": "str?", "changed_files": "list",
                                    "patch_sha256": "str", "greg_tests_passed": "bool", "worker": "dict"},
                                   filesystem="workspace-write", network="egress-allowlist",
                                   egress_allowlist=("api.anthropic.com",), data_classes=("project_sources",),
                                   binaries=tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",),
                                   tests=("tests/unit/test_greg_workers.py",),
                                   provenance={"source": "uniimente-kernel/greg/workers.py",
                                               "mechanism_from": "greg/builders.py ClaudeCodeBuilder; headless "
                                                                 "agent CLIs (Claude Code, Codex, Aider)"}),
                          _lazy("greg.workers", "commission")),
    "worker.appraise": (_builtin("worker.appraise", "work.appraise",
                                 "Independently appraise a WorkOrder: fresh clone, retained patch re-applied, "
                                 "scope/protected-surface checks, acceptance re-run with no network",
                                 "cli", "read_only", "work:", {"order": "str"},
                                 {"verdict": "str", "findings": "list", "changed_files": "list",
                                  "independent_tests": "list"},
                                 filesystem="read-scoped", data_classes=("project_sources",), retry_safe=True,
                                 binaries=tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",),
                                 tests=("tests/unit/test_greg_workers.py",),
                                 provenance={"source": "uniimente-kernel/greg/workers.py",
                                             "mechanism_from": "greg/appraisal.py separate re-derivation"}),
                        _lazy("greg.workers", "appraise")),
    "worker.team": (_builtin("worker.team", "work.team",
                             "Field a temporary worker team (Foundry #48) under one grant: its members' WorkOrders "
                             "run at once, each recorded and independently appraisable; the team dissolves",
                             "cli", "internal_write", "team:",
                             {"team": "str", "objective": "str", "max_budget_usd": "float",
                              "members": "list[{role, order}]"},
                             {"status": "str", "team": "dict", "members": "dict"},
                             filesystem="workspace-write", network="egress-allowlist",
                             egress_allowlist=("api.anthropic.com",), data_classes=("project_sources",),
                             binaries=tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",),
                             tests=("tests/unit/test_greg_teams.py",),
                             provenance={"source": "uniimente-kernel/greg/teams.py",
                                         "mechanism_from": "foundry/systems/teams.py (#48) through foundry.apply; "
                                                           "greg/workers.py commission"}),
                    _lazy("greg.teams", "field")),
    "browser.session": (_builtin("browser.session", "computer.browser_session",
                                 "Drive a disposable real browser through signed steps (navigate, type, click, "
                                 "select, extract, download) with per-step screenshots; stops at consequential "
                                 "steps, unprovisioned credentials and bot challenges",
                                 "browser", "internal_write", "web:", {"url": "str", "steps": "list",
                                                                       "session": "str?", "also_hosts": "list?",
                                                                       "on_challenge": "str?"},
                                 {"status": "str", "boundary": "str?", "steps": "list", "extracted": "dict",
                                  "trace_sha256": "str"},
                                 network="target-host-only", target_from="url", filesystem="workspace-write",
                                 data_classes=("public_web",), tests=("tests/unit/test_greg_computer.py",),
                                 provenance={"source": "uniimente-kernel/greg/computer.py",
                                             "mechanism_from": "Playwright (Apache-2.0) + installed Chromium"}),
                        _lazy("greg.computer", "session")),
    "browser.trace": (_builtin("browser.trace", "computer.browser_trace",
                               "Re-read a retained browser session trace and re-hash its screenshots",
                               "api", "read_only", "web:", {"session": "str"},
                               {"present": "bool", "status": "str", "screenshots_intact": "bool",
                                "extracted": "dict"}, filesystem="read-scoped", retry_safe=True,
                               tests=("tests/unit/test_greg_computer.py",),
                               provenance={"source": "uniimente-kernel/greg/computer.py"}),
                      _lazy("greg.computer", "session_status")),
    "mcp.call": (_builtin("mcp.call", "tool.mcp_call",
                          "Call one tool on a founder-installed MCP server, confined with no network and a read-only "
                          "filesystem; the server's own read-only claim is recorded, never trusted",
                          "app_integration", "read_only", "mcp:",
                          {"server": "str", "root": "path", "command": "list", "tool": "str", "arguments": "dict?",
                           "readable": "list[path]?"},
                          {"server": "str", "tool": "str", "result": "str|dict", "text": "str",
                           "result_sha256": "str", "trust": "str", "confinement": "dict"},
                          filesystem="read-scoped", retry_safe=True, data_classes=("project_sources",),
                          tests=("tests/unit/test_greg_mcp_tools.py", "tests/integration/test_greg_mcp_mission.py"),
                          provenance={"source": "uniimente-kernel/greg/mcp_tools.py",
                                      "mechanism_from": "Model Context Protocol (official Python SDK, MIT); "
                                                        "foundry/systems/mcp_gateway.py; relay_door namespace"}),
                 _lazy("greg.mcp_tools", "call")),
    "mcp.act": (_builtin("mcp.act", "tool.mcp_act",
                         "Call one tool on a founder-installed MCP server, or a remote one by URL, that may write "
                         "only the paths and reach only the hosts (through the relay) the founder approved for this "
                         "call; credentials by handle",
                         "app_integration", "external_contact", "mcp:",
                         {"server": "str", "root": "path?", "command": "list?", "url": "str?", "tool": "str",
                          "arguments": "dict?", "readable": "list[path]?", "writable": "list[path]?", "hosts": "list?",
                          "secrets": "dict?", "secret_files": "dict?", "bearer": "str?"},
                         {"server": "str", "tool": "str", "result": "str|dict", "text": "str",
                          "result_sha256": "str", "trust": "str", "confinement": "dict"},
                         network="signed-hosts", filesystem="named-write", data_classes=("project_sources",),
                         consequences={"parties": ["whoever the tool's server acts on or sends to"], "effects": [
                             {"effect": "The tool may write, send, change or delete whatever the approved paths, hosts "
                                        "and credentials allow. GREG cannot undo it.", "reversibility": "irreversible",
                              "correction": "only what the tool's own service offers"}]},
                         tests=("tests/unit/test_greg_mcp_act.py", "tests/integration/test_greg_mcp_act_mission.py"),
                         provenance={"source": "uniimente-kernel/greg/mcp_tools.py",
                                     "mechanism_from": "Model Context Protocol (official Python SDK, MIT); relay_door "
                                                       "namespace and door; the authority office's exact-scope decisions"}),
                _lazy("greg.mcp_tools", "act")),
    "daleobanks.verify": (_builtin("daleobanks.verify", "media.verify_draft",
                                   "DALEOBANKS EthicsGuard/Critic/PromptFirewall on a draft plus figure-to-source "
                                   "binding (DALEOBANKS code, DALEOBANKS interpreter); with ``cognition``, every "
                                   "sentence must be a claim GREG's evidence family answered as written",
                                   "cli", "read_only",
                                   "daleobanks:", {"daleobanks_root": "path", "draft": "path", "source": "path",
                                                   "python": "path?", "max_chars": "int?", "cognition": "dict?",
                                                   "content_type": "str?"},
                                   {"verdict": "str", "findings": "list", "draft_sha256": "str"},
                                   filesystem="read-scoped", binaries=(INTERPRETER,), retry_safe=True,
                                   data_classes=("project_sources",), tests=("tests/unit/test_greg_daleobanks_bridge.py",),
                                   provenance={"source": "uniimente-kernel/greg/daleobanks_bridge.py",
                                               "mechanism_from": "DALEOBANKS services/ethics_guard.py, critic.py, "
                                                                 "prompt_firewall.py"}),
                          _lazy("greg.daleobanks_bridge", "verify")),
    "daleobanks.publish": (_builtin("daleobanks.publish", "media.publish_request",
                                    "Request one publish through DALEOBANKS's own gate (decision ledger, LIVE kill "
                                    "switch, rate governor); a dry-run is reported as a block, never as a post",
                                    "cli", "external_contact", "daleobanks:",
                                    {"daleobanks_root": "path", "draft": "path", "python": "path?",
                                     "daleobanks_grant": "str?", "draft_id": "str?"},
                                    {"status": "str", "why": "str", "published": "dict", "daleobanks_ledger": "dict",
                                     "publish_gated": "list"},
                                    filesystem="workspace-write", binaries=(INTERPRETER,),
                                    # DALEOBANKS's X client (tweepy): the API and media-upload hosts. A confined
                                    # body's relay allows exactly these; nothing is reachable unless LIVE is armed.
                                    network="egress-allowlist", egress_allowlist=("api.twitter.com",
                                                                                  "upload.twitter.com"),
                                    data_classes=("public_web",), tests=("tests/unit/test_greg_daleobanks_bridge.py",),
                                    consequences={"parties": ["anyone who sees the post"], "effects": [
                                        {"effect": "If DALEOBANKS is live, the draft becomes public under its account.",
                                         "reversibility": "partial",
                                         "correction": "delete or correct the post; people may already have read or "
                                                       "copied it"}]},
                                    provenance={"source": "uniimente-kernel/greg/daleobanks_bridge.py",
                                                "mechanism_from": "DALEOBANKS services/multiplexer.py, "
                                                                  "social_base.py, ledger.py KillSwitch"}),
                           _lazy("greg.daleobanks_bridge", "publish")),
    "daleobanks.outcome": (_builtin("daleobanks.outcome", "media.publish_outcome",
                                    "Read DALEOBANKS's hash-chained ledger for this mission's publish request",
                                    "api", "read_only", "daleobanks:", {"none": "no parameters"},
                                    {"requested": "bool", "outcome": "str", "results": "list"},
                                    filesystem="read-scoped", retry_safe=True,
                                    tests=("tests/unit/test_greg_daleobanks_bridge.py",)),
                           _lazy("greg.daleobanks_bridge", "publish_status")),
}

STRENGTHENS["pipeline.inspect"] = ("routing", "proof", "settlement")
BUILTINS["pipeline.inspect"] = (_builtin("pipeline.inspect", "pipeline.inspect",
    "Inspect typed output of a successful action in this signed mission", "internal", "read_only",
    "pipeline:", {"action_id": "str", "field": "str", "type": "str"},
    {"available": "bool", "value": "typed data", "bindings": "list"}, retry_safe=True,
    strengthens=("routing", "proof", "settlement"), tests=("tests/integration/test_greg_pipeline.py",)),
    _lazy("greg.pipeline", "inspect"))
_INSTITUTION_TESTS = ("tests/unit/test_greg_institution.py", "tests/integration/test_greg_first_mission.py")
_INSTITUTION_SOURCE = {"source": "uniimente-kernel/greg/institution.py",
                       "mechanism_from": "greg/path.py developmental position; foundry/completion.yaml; "
                                         "cognition.dp_knapsack (exact selection)"}
BUILTINS.update({
    "institution.survey": (_builtin("institution.survey", "institution.survey",
                                    "Reconstruct the primary objective from GREG's developmental path and score the "
                                    "open buildable opportunities by a declared prior; founder-only items go to the "
                                    "decision queue", "api", "read_only", "institution:",
                                    {"kernel_root": "path", "effort_budget": "int 1..200"},
                                    {"objective": "dict", "founder_decisions": "list", "candidates": "list",
                                     "knapsack": "{values, weights, capacity}", "authority_created": "false"},
                                    filesystem="read-scoped", retry_safe=True, data_classes=("project_sources",),
                                    tests=_INSTITUTION_TESTS, provenance=_INSTITUTION_SOURCE),
                           _lazy("greg.institution", "survey")),
    "institution.compose": (_builtin("institution.compose", "institution.compose",
                                     "For each candidate: the existing capabilities, Foundry systems and code that "
                                     "advance it, and its CapabilityDeficits", "api", "read_only", "institution:",
                                     {"kernel_root": "path", "candidates": "list"},
                                     {"plans": "list", "composable": "int", "deficits": "int"},
                                     filesystem="read-scoped", retry_safe=True, data_classes=("project_sources",),
                                     tests=_INSTITUTION_TESTS, provenance=_INSTITUTION_SOURCE),
                            _lazy("greg.institution", "compose")),
    "institution.dossier": (_builtin("institution.dossier", "institution.dossier",
                                     "Deliver one private founder dossier: objective, decisions, exact selection "
                                     "against the greedy baseline, composition, frozen next work order, next step",
                                     "api", "internal_write", "deliver:",
                                     {"survey": "dict", "selection": "dict", "composition": "dict"},
                                     {"delivered": "path", "json": "path", "sha256": "str", "selected": "list"},
                                     filesystem="deliver-write", data_classes=("project_sources",),
                                     tests=_INSTITUTION_TESTS, provenance=_INSTITUTION_SOURCE),
                            _lazy("greg.institution", "dossier")),
    "institution.appraise": (_builtin("institution.appraise", "institution.appraise",
                                      "Independent sensor: re-survey the sources, re-prove optimality by a "
                                      "different algorithm, replay the baseline, refute a dossier that does not hold",
                                      "api", "read_only", "institution:", {"kernel_root": "path"},
                                      {"verdict": "VERIFIED|REFUTED|ABSENT", "findings": "list", "checked": "int"},
                                      filesystem="read-scoped", retry_safe=True, data_classes=("project_sources",),
                                      tests=_INSTITUTION_TESTS, provenance=_INSTITUTION_SOURCE),
                             _lazy("greg.institution", "appraise")),
})

_ORGAN_SOURCE = {"source": "uniimente-kernel/greg/organs.py",
                 "mechanism_from": "scripts/organ_bridge_live.py (#171); adapters/bridge_transport.py; "
                                   "greg/organ_bridge.py; DALEOBANKS services/idea_refinery.py; WMI "
                                   "src/services/opportunity_intake.py"}
_GIT = tuple(b for b in ("/usr/bin/git",) if Path(b).exists()) or ("/usr/bin/git",)
BUILTINS.update({
    "organ.exchange": (_builtin("organ.exchange", "organ.signed_exchange",
                                "DALEOBANKS refines a seed into a signed OpportunityPacket and WealthMachine answers "
                                "with a signed VentureAssessment, each in its own checkout and founder-declared "
                                "interpreter (inside read roots), with no network; GREG verifies both, binds them to "
                                "this mission's one trace and has a second WealthMachine process re-derive the answer",
                                "cli", "internal_write", "organ:",
                                {"daleobanks_root": "path", "daleobanks_python": "path", "wealthmachine_root": "path",
                                 "wealthmachine_python": "path", "seed": "str", "timeout_seconds": "int?"},
                                {"trace_id": "str", "packet_id": "str", "assessment": "dict",
                                 "appraisal_verdict": "REPRODUCED|REFUTED", "transport_verified": "bool",
                                 "sender_identity_isolated": "bool", "key_holders": "dict", "organ_heads": "dict"},
                                filesystem="workspace-write", binaries=_GIT, data_classes=("project_sources",),
                                tests=("tests/unit/test_greg_organs.py", "tests/integration/test_one_machine.py"),
                                provenance=_ORGAN_SOURCE),
                       _lazy("greg.organs", "exchange")),
    "organ.status": (_builtin("organ.status", "organ.exchange_status",
                              "This mission's organ facts as retained: organs observed, transport verification, "
                              "trace binding and the latest organ appraisal verdict", "api", "read_only", "organ:",
                              {"(none)": "reads this mission's journal"}, {"verdict": "str|null", "organs_observed": "list", "transport_verified": "bool",
                                   "trace_ids": "list"},
                              retry_safe=True, tests=("tests/unit/test_greg_organs.py",), provenance=_ORGAN_SOURCE),
                     _lazy("greg.organs", "status")),
})

# Cognitive families are the SAME capability manifests/genomes, lazily executed.
# No second intelligence registry, event store, runtime, policy or model router.
from greg.cognition.catalog import builtin_entries as _cognitive_entries  # noqa: E402
BUILTINS.update(_cognitive_entries(CapabilityManifest, _lazy))
from greg.backup import builtin_entries as _bk; BUILTINS.update(_bk(CapabilityManifest, _lazy))  # noqa: E402,E702
from greg.outcome_records import builtin_entries as _orec; BUILTINS.update(_orec(CapabilityManifest, _lazy))  # noqa: E402,E702


# -- Linux desktop OS-automation route (directive S31.A5, gap-map unit D31-D) ---------------------------------------
# The macOS body has osascript and screencapture; the Linux body had nothing on the os_automation and visual routes.
# Acquire before building: these adapters speak to the X server through the system's own client libraries (libX11,
# and the XTEST extension in libXtst for synthetic input), and read the accessibility tree through libatspi, the
# AT-SPI client every Linux desktop ships. No new package, no daemon of GREG's own, no keyboard remapping and no
# privilege: an input the X server or the user's session refuses stays refused. Keyboard and pointer input is
# ``external_contact`` (a keystroke into another program may leave the machine), so it runs only under a founder grant;
# both name the window they act on, and are refused unless that window holds the focus or contains the point.
LINUX_X11_LIBRARY, LINUX_XTEST_LIBRARY, LINUX_ATSPI_LIBRARY = "libX11.so.6", "libXtst.so.6", "libatspi.so.0"
LINUX_MAX_WINDOWS, LINUX_MAX_TEXT, LINUX_MAX_A11Y_NODES = 256, 200, 500
LINUX_A11Y_SECONDS = 30
_LINUX_LIBS: dict = {}
import ctypes as _ctypes  # noqa: E402  (this section only; the libraries load on first call)


def _linux_library(name: str):
    import ctypes
    if name not in _LINUX_LIBS:
        try:
            _LINUX_LIBS[name] = ctypes.CDLL(name)
        except OSError as exc:
            raise CapabilityError(f"{name} is not installed on this body: {exc}") from None
    return _LINUX_LIBS[name]


class _XWindowAttributes(_ctypes.Structure):
    _fields_ = [("x", _ctypes.c_int), ("y", _ctypes.c_int), ("width", _ctypes.c_int), ("height", _ctypes.c_int),
                ("border_width", _ctypes.c_int), ("depth", _ctypes.c_int), ("visual", _ctypes.c_void_p), ("root", _ctypes.c_ulong),
                ("c_class", _ctypes.c_int), ("bit_gravity", _ctypes.c_int), ("win_gravity", _ctypes.c_int),
                ("backing_store", _ctypes.c_int), ("backing_planes", _ctypes.c_ulong), ("backing_pixel", _ctypes.c_ulong),
                ("save_under", _ctypes.c_int), ("colormap", _ctypes.c_ulong), ("map_installed", _ctypes.c_int),
                ("map_state", _ctypes.c_int), ("all_event_masks", _ctypes.c_long), ("your_event_mask", _ctypes.c_long),
                ("do_not_propagate_mask", _ctypes.c_long), ("override_redirect", _ctypes.c_int), ("screen", _ctypes.c_void_p)]


class _XImage(_ctypes.Structure):
    _fields_ = [("width", _ctypes.c_int), ("height", _ctypes.c_int), ("xoffset", _ctypes.c_int), ("format", _ctypes.c_int),
                ("data", _ctypes.POINTER(_ctypes.c_ubyte)), ("byte_order", _ctypes.c_int), ("bitmap_unit", _ctypes.c_int),
                ("bitmap_bit_order", _ctypes.c_int), ("bitmap_pad", _ctypes.c_int), ("depth", _ctypes.c_int),
                ("bytes_per_line", _ctypes.c_int), ("bits_per_pixel", _ctypes.c_int), ("red_mask", _ctypes.c_ulong),
                ("green_mask", _ctypes.c_ulong), ("blue_mask", _ctypes.c_ulong), ("obdata", _ctypes.c_void_p),
                ("create_image", _ctypes.c_void_p), ("destroy_image", _ctypes.CFUNCTYPE(_ctypes.c_int, _ctypes.c_void_p)),
                ("get_pixel", _ctypes.c_void_p), ("put_pixel", _ctypes.c_void_p), ("sub_image", _ctypes.c_void_p),
                ("add_pixel", _ctypes.c_void_p)]


def _x11():
    """libX11 with the signatures these adapters use (64-bit XIDs need explicit types)."""
    import ctypes as c
    lib = _linux_library(LINUX_X11_LIBRARY)
    if getattr(lib, "_greg_typed", False):
        return lib
    d, w, ul, i, p = c.c_void_p, c.c_ulong, c.c_ulong, c.c_int, c.POINTER
    sig = {"XOpenDisplay": (d, [c.c_char_p]), "XCloseDisplay": (i, [d]), "XDefaultRootWindow": (w, [d]),
           "XQueryTree": (i, [d, w, p(w), p(w), p(p(w)), p(c.c_uint)]), "XFree": (i, [c.c_void_p]),
           "XGetWindowAttributes": (i, [d, w, p(_XWindowAttributes)]),
           "XTranslateCoordinates": (i, [d, w, w, i, i, p(i), p(i), p(w)]),
           "XInternAtom": (ul, [d, c.c_char_p, i]),
           "XGetWindowProperty": (i, [d, w, ul, c.c_long, c.c_long, i, ul, p(ul), p(i), p(ul), p(ul),
                                      p(p(c.c_ubyte))]),
           "XFetchName": (i, [d, w, p(c.c_char_p)]), "XGetInputFocus": (i, [d, p(w), p(i)]),
           "XSetInputFocus": (i, [d, w, i, ul]), "XKeysymToKeycode": (c.c_ubyte, [d, ul]),
           "XKeycodeToKeysym": (ul, [d, c.c_ubyte, i]), "XStringToKeysym": (ul, [c.c_char_p]),
           "XQueryPointer": (i, [d, w, p(w), p(w), p(i), p(i), p(i), p(i), p(c.c_uint)]),
           "XGetImage": (p(_XImage), [d, w, i, i, c.c_uint, c.c_uint, ul, i]),
           "XSync": (i, [d, i]), "XFlush": (i, [d]), "XDisplayWidth": (i, [d, i]), "XDisplayHeight": (i, [d, i]),
           "XDefaultScreen": (i, [d]), "XGrabServer": (i, [d]), "XUngrabServer": (i, [d])}
    for name, (restype, argtypes) in sig.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = restype, argtypes
    lib._greg_typed = True
    return lib


def _xtest():
    import ctypes as c
    lib = _linux_library(LINUX_XTEST_LIBRARY)
    if not getattr(lib, "_greg_typed", False):
        for name, argtypes in (("XTestFakeKeyEvent", [c.c_void_p, c.c_uint, c.c_int, c.c_ulong]),
                               ("XTestFakeButtonEvent", [c.c_void_p, c.c_uint, c.c_int, c.c_ulong]),
                               ("XTestFakeMotionEvent", [c.c_void_p, c.c_int, c.c_int, c.c_int, c.c_ulong]),
                               ("XTestQueryExtension", [c.c_void_p] + [c.POINTER(c.c_int)] * 4)):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = c.c_int, argtypes
        lib._greg_typed = True
    return lib


_X_ERRORS: list = []
_X_ERROR_HANDLER = None


class _XDisplay:
    """One X connection for one call. X errors are collected instead of killing the process (Xlib's default)."""

    def __enter__(self):
        import ctypes as c
        global _X_ERROR_HANDLER
        lib = _x11()
        if _X_ERROR_HANDLER is None:
            def handler(_display, event):  # XErrorEvent: type, display, resourceid, serial, error_code, ...
                _X_ERRORS.append(c.cast(event, c.POINTER(c.c_ubyte * 40)).contents[32])
                return 0
            _X_ERROR_HANDLER = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)(handler)
            lib.XSetErrorHandler.restype = c.c_void_p
            lib.XSetErrorHandler.argtypes = [c.c_void_p]
            lib.XSetErrorHandler(c.cast(_X_ERROR_HANDLER, c.c_void_p))
        name = os.environ.get("DISPLAY", "")
        if not name:
            raise CapabilityError("no X display: DISPLAY is not set for this body", failure_class="transient")
        self.lib, self.display = lib, lib.XOpenDisplay(name.encode())
        if not self.display:
            raise CapabilityError(f"cannot open X display {name!r}", failure_class="transient")
        self.root = lib.XDefaultRootWindow(self.display)
        self.grabbed = False
        _X_ERRORS.clear()
        return self

    def hold(self) -> None:
        """Grab the server: until ``release`` no other client's request runs, so the focus and stacking this call
        checks cannot change before its last synthetic event (a window manager's focus change waits behind it)."""
        self.lib.XGrabServer(self.display)
        self.grabbed = True

    def release(self) -> None:
        if self.grabbed:
            self.lib.XUngrabServer(self.display)
            self.lib.XFlush(self.display)
            self.grabbed = False

    def sync(self, what: str) -> None:
        self.lib.XSync(self.display, 0)
        if _X_ERRORS:
            codes, _X_ERRORS[:] = list(_X_ERRORS), []
            raise CapabilityError(f"the X server refused {what} (X error codes {codes})")

    def __exit__(self, *exc):
        self.release()
        self.lib.XCloseDisplay(self.display)

    def attributes(self, window: int):
        attrs = _XWindowAttributes()
        if not self.lib.XGetWindowAttributes(self.display, window, attrs):
            _X_ERRORS.clear()
            raise CapabilityError(f"window {window:#x} does not exist on this display")
        _X_ERRORS.clear()
        return attrs

    def origin(self, window: int) -> tuple[int, int]:
        import ctypes as c
        x, y, child = c.c_int(), c.c_int(), c.c_ulong()
        self.lib.XTranslateCoordinates(self.display, window, self.root, 0, 0, x, y, child)
        return x.value, y.value

    def name(self, window: int) -> str:
        import ctypes as c
        utf8 = self.lib.XInternAtom(self.display, b"UTF8_STRING", 0)
        net_name = self.lib.XInternAtom(self.display, b"_NET_WM_NAME", 0)
        kind, fmt, count, after, data = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.POINTER(c.c_ubyte)()
        if (self.lib.XGetWindowProperty(self.display, window, net_name, 0, 1024, 0, utf8, kind, fmt, count, after,
                                        data) == 0 and data and count.value):
            text = bytes(data[:count.value]).decode("utf-8", "replace")
            self.lib.XFree(data)
            return text
        if data:
            self.lib.XFree(data)
        legacy = c.c_char_p()
        if self.lib.XFetchName(self.display, window, c.byref(legacy)) and legacy.value is not None:
            text = legacy.value.decode("latin-1")
            self.lib.XFree(legacy)
            return text
        return ""

    def window_list(self) -> list[int]:
        """The window manager's client list (EWMH) when one runs, else the root's mapped children."""
        import ctypes as c
        clients = self.lib.XInternAtom(self.display, b"_NET_CLIENT_LIST", 1)
        if clients:
            kind, fmt, count, after, data = (c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(),
                                             c.POINTER(c.c_ubyte)())
            if (self.lib.XGetWindowProperty(self.display, self.root, clients, 0, 4096, 0, 33, kind, fmt, count,
                                            after, data) == 0 and data and fmt.value == 32):
                ids = list(c.cast(data, c.POINTER(c.c_ulong))[:count.value])
                self.lib.XFree(data)
                return ids
            if data:
                self.lib.XFree(data)
        root, parent, children, n = c.c_ulong(), c.c_ulong(), c.POINTER(c.c_ulong)(), c.c_uint()
        if not self.lib.XQueryTree(self.display, self.root, root, parent, children, n):
            raise CapabilityError("XQueryTree failed on the root window")
        ids = list(children[:n.value]) if children else []
        if children:
            self.lib.XFree(children)
        return [w for w in ids if self.attributes(w).map_state == 2]  # IsViewable

    def describe(self, window: int) -> dict:
        attrs = self.attributes(window)
        x, y = self.origin(window)
        return {"window": window, "name": self.name(window), "x": x, "y": y, "width": attrs.width,
                "height": attrs.height, "viewable": attrs.map_state == 2}

    def focus(self) -> int:
        import ctypes as c
        window, revert = c.c_ulong(), c.c_int()
        self.lib.XGetInputFocus(self.display, window, revert)
        return window.value

    def contains(self, ancestor: int, window: int) -> bool:
        import ctypes as c
        for _ in range(64):
            if window == ancestor:
                return True
            if window in (0, 1, self.root):    # None, PointerRoot, the root itself
                return False
            root, parent, children, n = c.c_ulong(), c.c_ulong(), c.POINTER(c.c_ulong)(), c.c_uint()
            if not self.lib.XQueryTree(self.display, window, root, parent, children, n):
                return False
            if children:
                self.lib.XFree(children)
            window = parent.value
        return False

    def xtest(self):
        import ctypes as c
        lib = _xtest()
        a, b, m, n = c.c_int(), c.c_int(), c.c_int(), c.c_int()
        if not lib.XTestQueryExtension(self.display, a, b, m, n):
            raise CapabilityError("the X server does not offer the XTEST extension; synthetic input refused")
        return lib


def _linux_window_param(params) -> int:
    value = params.get("window")
    try:
        window = int(value, 0) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        raise CapabilityError("window must name one X window id (from linux.windows)") from None
    if window <= 0:
        raise CapabilityError("window must name one X window id (from linux.windows)")
    return window


def linux_windows(params, ctx: InvocationContext) -> dict:
    """List the desktop's top-level windows: id, title, geometry; and which one holds the keyboard focus."""
    with _XDisplay() as x:
        rows = [x.describe(w) for w in x.window_list()[:LINUX_MAX_WINDOWS]]
        focus = x.focus()
        for row in rows:
            row["focused"] = x.contains(row["window"], focus)
        x.sync("the window listing")
    return {"windows": rows, "count": len(rows), "truncated": len(rows) == LINUX_MAX_WINDOWS, "focus": focus}


_SPECIAL_KEYS = {"\n": "Return", "\t": "Tab", " ": "space"}
_MODIFIERS = {"ctrl": "Control_L", "control": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L"}


def _keysym(x, name: str) -> int:
    keysym = x.lib.XStringToKeysym(name.encode())
    if not keysym:
        raise CapabilityError(f"unknown key name {name!r}")
    return keysym


def _char_keysym(char: str) -> int:
    if char in _SPECIAL_KEYS:
        return {"\n": 0xff0d, "\t": 0xff09, " ": 0x20}[char]
    code = ord(char)
    if 0x20 < code < 0x7f or 0xa0 <= code <= 0xff:
        return code                                # Latin-1 keysyms equal their code points
    if code > 0xff:
        return 0x01000000 | code                   # X11 Unicode keysym
    raise CapabilityError(f"control character {code:#x} cannot be typed")


def _keystrokes(x, keysym: int, label: str) -> list[tuple[int, bool]]:
    """(keycode, shifted) for one keysym on the current keyboard map; never remaps the keyboard."""
    keycode = x.lib.XKeysymToKeycode(x.display, keysym)
    if not keycode:
        raise CapabilityError(f"{label!r} is not on this keyboard's map; GREG does not remap the keyboard")
    if x.lib.XKeycodeToKeysym(x.display, keycode, 0) == keysym:
        return [(keycode, False)]
    if x.lib.XKeycodeToKeysym(x.display, keycode, 1) == keysym:
        return [(keycode, True)]
    raise CapabilityError(f"{label!r} needs a modifier this route does not press")


def linux_keyboard(params, ctx: InvocationContext) -> dict:
    """Type ``text`` (or press one ``key`` chord such as ``ctrl+l``) into ``window``, only while it holds the focus.

    ``focus: true`` asks the X server to give ``window`` the focus first; the check still runs afterwards, so a window
    manager that keeps the focus elsewhere means nothing is typed."""
    window = _linux_window_param(params)
    text, chord = params.get("text"), params.get("key")
    if (text is None) == (chord is None):
        raise CapabilityError("give exactly one of text or key")
    if text is not None and (not isinstance(text, str) or not text or len(text) > LINUX_MAX_TEXT):
        raise CapabilityError(f"text must be 1..{LINUX_MAX_TEXT} characters")
    with _XDisplay() as x:
        x.attributes(window)
        if params.get("focus"):
            x.lib.XSetInputFocus(x.display, window, 2, 0)   # RevertToParent, CurrentTime
            x.sync(f"focusing window {window:#x}")
        x.hold()   # from the focus check to the last key event no other client runs: the focus cannot move between
        focus = x.focus()
        if not x.contains(window, focus):
            raise CapabilityError(f"window {window:#x} does not hold the keyboard focus ({focus:#x} does); nothing "
                                  "was typed")
        xtest, shift = x.xtest(), x.lib.XKeysymToKeycode(x.display, _keysym(x, "Shift_L"))
        if chord is not None:
            parts = [p.strip() for p in str(chord).split("+") if p.strip()]
            if not parts or len(parts) > 4:
                raise CapabilityError("key must be one key, optionally with up to three modifiers (ctrl+shift+t)")
            held = [x.lib.XKeysymToKeycode(x.display, _keysym(x, _MODIFIERS[m.lower()])) if m.lower() in _MODIFIERS
                    else None for m in parts[:-1]]
            if None in held:
                raise CapabilityError(f"unknown modifier in {chord!r}; use ctrl, shift, alt or super")
            (keycode, shifted), = _keystrokes(x, _keysym(x, parts[-1]), parts[-1])
            sequence = [(keycode, shifted, held)]
        else:
            sequence = [(k, s, []) for ch in text for (k, s) in _keystrokes(x, _char_keysym(ch), ch)]
        for keycode, shifted, held in sequence:
            down = list(held) + ([shift] if shifted else [])
            for mod in down:
                xtest.XTestFakeKeyEvent(x.display, mod, 1, 0)
            xtest.XTestFakeKeyEvent(x.display, keycode, 1, 0)
            xtest.XTestFakeKeyEvent(x.display, keycode, 0, 0)
            for mod in reversed(down):
                xtest.XTestFakeKeyEvent(x.display, mod, 0, 0)
        x.sync("the synthetic key events")
        x.release()
    return {"window": window, "keystrokes": len(sequence), "typed": text if text is not None else None,
            "chord": chord}


def linux_pointer(params, ctx: InvocationContext) -> dict:
    """Move the pointer to (x, y) inside ``window`` (window coordinates) and optionally click ``button`` 1-3."""
    window = _linux_window_param(params)
    try:
        px, py = int(params["x"]), int(params["y"])
    except (KeyError, TypeError, ValueError):
        raise CapabilityError("x and y must be integers in window coordinates") from None
    button = params.get("button")
    try:
        clicks = int(params.get("clicks", 1))
    except (TypeError, ValueError):
        raise CapabilityError("clicks must be an integer 1..3") from None
    if button is not None and (isinstance(button, bool) or button not in (1, 2, 3)):
        raise CapabilityError("button must be 1 (left), 2 (middle) or 3 (right)")
    if not 1 <= clicks <= 3:
        raise CapabilityError("clicks must be 1..3")
    with _XDisplay() as x:
        x.hold()   # from the geometry and stacking checks to the click no other client runs: nothing can move above
        attrs = x.attributes(window)
        if not (attrs.map_state == 2 and 0 <= px < attrs.width and 0 <= py < attrs.height):
            raise CapabilityError(f"({px}, {py}) is not inside viewable window {window:#x} "
                                  f"({attrs.width}x{attrs.height}); the pointer was not moved")
        ox, oy = x.origin(window)
        xtest = x.xtest()
        xtest.XTestFakeMotionEvent(x.display, -1, ox + px, oy + py, 0)
        x.sync("the pointer motion")
        import ctypes as c
        # Descend the stacking from the root along the windows under the pointer: the click is on ``window`` only
        # when that path passes through it (a window manager's frame around it is on the path, a window above is not).
        hit, under, arrived = False, x.root, None
        for _ in range(64):
            root, child, rx, ry, wx, wy, mask = (c.c_ulong(), c.c_ulong(), c.c_int(), c.c_int(), c.c_int(),
                                                 c.c_int(), c.c_uint())
            x.lib.XQueryPointer(x.display, under, root, child, rx, ry, wx, wy, mask)
            arrived = arrived or (rx.value, ry.value)
            if not child.value or child.value == under:
                break
            under = child.value
            if under == window:
                hit = True
                break
        if arrived != (ox + px, oy + py):
            raise CapabilityError("the pointer did not arrive where it was sent; no click was made")
        if button is not None:
            if not hit:
                raise CapabilityError(f"another window covers ({px}, {py}) of {window:#x}; no click was made")
            for _ in range(clicks):
                xtest.XTestFakeButtonEvent(x.display, button, 1, 0)
                xtest.XTestFakeButtonEvent(x.display, button, 0, 0)
            x.sync("the synthetic click")
        x.release()
    return {"window": window, "root_x": ox + px, "root_y": oy + py, "button": button,
            "clicks": clicks if button is not None else 0, "on_window": hit}


def _png(width: int, height: int, rows) -> bytes:
    import struct
    import zlib

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
    raw = b"".join(b"\x00" + row for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def linux_screenshot(params, ctx: InvocationContext) -> dict:
    """Capture the screen, or one ``window``, as a PNG in the mission workspace (24-bit TrueColor displays)."""
    import ctypes as c
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    out = _inside(ctx.workspace / params.get("name", "screen.png"), (ctx.workspace,))
    with _XDisplay() as x:
        if params.get("window") is not None:
            drawable = _linux_window_param(params)
            attrs = x.attributes(drawable)
            if attrs.map_state != 2:
                raise CapabilityError(f"window {drawable:#x} is not viewable; nothing to capture")
            width, height = attrs.width, attrs.height
        else:
            drawable = x.root
            screen = x.lib.XDefaultScreen(x.display)
            width, height = x.lib.XDisplayWidth(x.display, screen), x.lib.XDisplayHeight(x.display, screen)
        image = x.lib.XGetImage(x.display, drawable, 0, 0, width, height, 0xffffffff, 2)   # AllPlanes, ZPixmap
        if not image:
            _X_ERRORS.clear()
            raise CapabilityError("the X server returned no image (window obscured or off-screen?)")
        try:
            img = image.contents
            masks = (img.red_mask, img.green_mask, img.blue_mask)
            if img.bits_per_pixel != 32 or masks != (0xff0000, 0xff00, 0xff) or img.byte_order != 0:
                raise CapabilityError(f"unsupported pixel layout ({img.bits_per_pixel} bpp, masks "
                                      f"{[hex(m) for m in masks]}, byte order {img.byte_order}); nothing written")
            data = c.string_at(img.data, img.bytes_per_line * img.height)
            rows = []
            for y in range(img.height):
                line = data[y * img.bytes_per_line:y * img.bytes_per_line + 4 * img.width]
                rgb = bytearray(3 * img.width)
                rgb[0::3], rgb[1::3], rgb[2::3] = line[2::4], line[1::4], line[0::4]
                rows.append(bytes(rgb))
        finally:
            image.contents.destroy_image(c.cast(image, c.c_void_p))
    png = _png(width, height, rows)
    out.write_bytes(png)
    return {"path": str(out), "sha256": hashlib.sha256(png).hexdigest(), "width": width, "height": height,
            "window": drawable}


def _atspi_tree(max_depth: int, max_nodes: int) -> dict:
    """Walk the AT-SPI desktop: name, role and children of each accessible, breadth-bounded. Runs in a child."""
    import ctypes as c
    lib = _linux_library(LINUX_ATSPI_LIBRARY)
    glib, gobject = _linux_library("libglib-2.0.so.0"), _linux_library("libgobject-2.0.so.0")
    acc, err = c.c_void_p, c.POINTER(c.c_void_p)
    lib.atspi_init.restype = c.c_int
    lib.atspi_set_timeout.argtypes = [c.c_int, c.c_int]
    lib.atspi_get_desktop.restype, lib.atspi_get_desktop.argtypes = acc, [c.c_int]
    for name in ("atspi_accessible_get_name", "atspi_accessible_get_role_name"):
        getattr(lib, name).restype, getattr(lib, name).argtypes = c.c_void_p, [acc, err]
    lib.atspi_accessible_get_child_count.restype = c.c_int
    lib.atspi_accessible_get_child_count.argtypes = [acc, err]
    lib.atspi_accessible_get_child_at_index.restype = acc
    lib.atspi_accessible_get_child_at_index.argtypes = [acc, c.c_int, err]
    glib.g_free.argtypes, gobject.g_object_unref.argtypes = [c.c_void_p], [c.c_void_p]
    glib.g_error_free.argtypes = [c.c_void_p]
    if lib.atspi_init() not in (0, 1):
        raise CapabilityError("AT-SPI could not start: no accessibility bus is reachable")
    lib.atspi_set_timeout(5000, 15000)
    failures: list = []

    def call(fn, *args):
        error = c.c_void_p()
        value = fn(*args, c.byref(error))
        if error.value:
            message = c.cast(c.cast(error, c.POINTER(c.c_void_p))[1], c.c_char_p).value  # GError.message
            failures.append((message or b"").decode("utf-8", "replace")[:200])
            glib.g_error_free(error)
            return None
        return value

    def text(fn, node) -> str:
        raw = call(fn, node)
        if not raw:
            return ""
        value = c.string_at(raw).decode("utf-8", "replace")
        glib.g_free(raw)
        return value

    desktop = lib.atspi_get_desktop(0)
    if not desktop:
        raise CapabilityError("AT-SPI returned no desktop: the accessibility registry is not running")
    nodes, queue = [], [(desktop, 0, None)]
    while queue and len(nodes) < max_nodes:
        node, depth, parent = queue.pop(0)
        count = call(lib.atspi_accessible_get_child_count, node)
        row = {"id": len(nodes), "parent": parent, "depth": depth,
               "name": text(lib.atspi_accessible_get_name, node),
               "role": text(lib.atspi_accessible_get_role_name, node), "children": count or 0}
        nodes.append(row)
        if depth < max_depth:
            for index in range(min(count or 0, max_nodes)):
                child = call(lib.atspi_accessible_get_child_at_index, node, index)
                if child:
                    queue.append((child, depth + 1, row["id"]))
        gobject.g_object_unref(node)
    for node, _, _ in queue:
        gobject.g_object_unref(node)
    if failures and len(nodes) == 1 and not nodes[0]["role"]:
        raise CapabilityError("the accessibility registry did not answer: " + failures[0])
    return {"nodes": nodes, "truncated": bool(queue), "errors": failures[:20]}


def linux_accessibility(params, ctx: InvocationContext) -> dict:
    """Read the AT-SPI accessibility tree (applications, windows, controls: name and role), depth- and size-bounded.

    The walk runs in a child process so a silent accessibility bus costs a timeout, never a stuck body."""
    try:
        max_depth = int(params.get("max_depth", 6))
        max_nodes = int(params.get("max_nodes", LINUX_MAX_A11Y_NODES))
    except (TypeError, ValueError):
        raise CapabilityError("max_depth and max_nodes must be integers") from None
    if not (0 <= max_depth <= 20 and 1 <= max_nodes <= LINUX_MAX_A11Y_NODES):
        raise CapabilityError(f"max_depth must be 0..20 and max_nodes 1..{LINUX_MAX_A11Y_NODES}")
    script = ("import json, sys\nfrom greg.capabilities import CapabilityError, _atspi_tree\ntry:\n"
              "    print(json.dumps(_atspi_tree(int(sys.argv[1]), int(sys.argv[2]))))\n"
              "except CapabilityError as exc:\n    print(json.dumps({'refused': str(exc)}))\n")
    try:
        proc = subprocess.run([sys.executable, "-c", script, str(max_depth), str(max_nodes)], cwd=str(KERNEL_ROOT),
                              capture_output=True, text=True, timeout=LINUX_A11Y_SECONDS)
    except subprocess.TimeoutExpired:
        raise CapabilityError(f"the accessibility bus did not answer within {LINUX_A11Y_SECONDS}s",
                              failure_class="transient") from None
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        if proc.returncode < 0:   # libatspi aborts the process when the accessibility bus vanishes mid-call
            raise CapabilityError(f"the accessibility client was killed by signal {-proc.returncode} (no reachable "
                                  "accessibility bus?): " + proc.stderr[-300:], failure_class="transient") from None
        raise CapabilityError("the accessibility reader failed: " + proc.stderr[-300:],
                              failure_class="executor_error") from None
    if "refused" in result:
        raise CapabilityError(result["refused"])
    return result


def _linux_x_available() -> tuple[bool, str]:
    if not os.environ.get("DISPLAY"):
        return False, "no X display: DISPLAY is not set for this body"
    for name in (LINUX_X11_LIBRARY, LINUX_XTEST_LIBRARY):
        try:
            _linux_library(name)
        except CapabilityError as missing:
            return False, str(missing)
    return True, "available"


def _linux_a11y_available() -> tuple[bool, str]:
    try:
        _linux_library(LINUX_ATSPI_LIBRARY)
    except CapabilityError as missing:
        return False, str(missing)
    if not (os.environ.get("AT_SPI_BUS_ADDRESS") or os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            or os.environ.get("DISPLAY")):
        return False, "no accessibility bus: neither AT_SPI_BUS_ADDRESS, a session bus nor an X display is set"
    return True, "available"


_LINUX_TESTS = ("tests/integration/test_greg_linux_desktop.py",)
_LINUX_SOURCE = {"source": "uniimente-kernel/greg/capabilities.py",
                 "mechanism_from": "system libX11 + XTEST (libXtst) and AT-SPI (libatspi) through ctypes; "
                                   "the macOS osascript/screencapture routes' Linux counterpart",
                 "directive": "S31.A5 (D31-D)"}
STRENGTHENS.update({"linux.windows": ("proof", "routing"), "linux.keyboard": ("settlement", "routing"),
                    "linux.pointer": ("settlement", "routing"), "linux.screenshot": ("proof",),
                    "linux.accessibility": ("proof", "routing")})
# The program that receives the input decides what it does, so no smaller effect can be promised for either one.
_LINUX_INPUT_CAUSES = {"parties": ["whoever the program in that window acts on or sends to"], "effects": [
    {"effect": "The program in that window acts on the input as if a person had given it. It may send, publish, buy, "
               "overwrite or delete, and some of that cannot be undone.", "reversibility": "irreversible",
     "correction": "undo it in that program, where it offers that"}]}
BUILTINS.update({
    "linux.windows": (_builtin("linux.windows", "desktop.observe",
                               "List the Linux desktop's top-level windows: id, title, geometry and focus", "os_automation",
                               "read_only", "desktop:", {"none": "no parameters"},
                               {"windows": "list", "count": "int", "truncated": "bool", "focus": "int"},
                               platforms=("linux",), retry_safe=True, data_classes=("screen_content",),
                               tests=_LINUX_TESTS, provenance=_LINUX_SOURCE), linux_windows),
    "linux.keyboard": (_builtin("linux.keyboard", "desktop.keyboard",
                                "Type text or press one key chord into one named window, only while it holds the "
                                "keyboard focus (XTEST)", "os_automation", "external_contact", "desktop:",
                                {"window": "int", "text": "str?", "key": "str?", "focus": "bool?"},
                                {"window": "int", "keystrokes": "int", "typed": "str|null", "chord": "str|null"},
                                platforms=("linux",), tests=_LINUX_TESTS, provenance=_LINUX_SOURCE,
                                consequences=_LINUX_INPUT_CAUSES), linux_keyboard),
    "linux.pointer": (_builtin("linux.pointer", "desktop.pointer",
                               "Move the pointer to a point inside one named window and optionally click (XTEST)",
                               "os_automation", "external_contact", "desktop:",
                               {"window": "int", "x": "int", "y": "int", "button": "int?", "clicks": "int?"},
                               {"window": "int", "root_x": "int", "root_y": "int", "button": "int|null",
                                "clicks": "int", "on_window": "bool"},
                               platforms=("linux",), tests=_LINUX_TESTS, provenance=_LINUX_SOURCE,
                               consequences=_LINUX_INPUT_CAUSES), linux_pointer),
    "linux.screenshot": (_builtin("linux.screenshot", "screen.capture",
                                  "Capture the Linux screen, or one window, as a PNG in the workspace", "visual",
                                  "read_only", "screen:", {"name": "str?", "window": "int?"},
                                  {"path": "str", "sha256": "str", "width": "int", "height": "int", "window": "int"},
                                  platforms=("linux",), data_classes=("screen_content",), tests=_LINUX_TESTS,
                                  provenance=_LINUX_SOURCE), linux_screenshot),
    "linux.accessibility": (_builtin("linux.accessibility", "desktop.accessibility",
                                     "Read the AT-SPI accessibility tree: applications, windows and controls by name "
                                     "and role, bounded", "os_automation", "read_only", "desktop:",
                                     {"max_depth": "int?", "max_nodes": "int?"},
                                     {"nodes": "list", "truncated": "bool", "errors": "list"},
                                     platforms=("linux",), retry_safe=True, data_classes=("screen_content",),
                                     tests=_LINUX_TESTS, provenance=_LINUX_SOURCE), linux_accessibility),
})
AVAILABLE_AT_CALL_TIME.update({"linux.windows": _linux_x_available, "linux.keyboard": _linux_x_available,
                               "linux.pointer": _linux_x_available, "linux.screenshot": _linux_x_available,
                               "linux.accessibility": _linux_a11y_available})


class CapabilityRegistry:
    """In-memory projection of capability events retained on the canonical spine."""

    def __init__(self):
        self.manifests: dict[str, CapabilityManifest] = {}
        self.adapters: dict[str, object] = {}
        self.state: dict[str, str] = {}
        self.genomes = GenomeRegistry()

    def register(self, manifest: CapabilityManifest, adapter, *, state: str) -> None:
        if state not in STATES:
            raise CapabilityError(f"unknown state {state}")
        problems = manifest.validate()
        if problems:
            raise CapabilityError(f"invalid manifest {manifest.capability_id}: {problems}")
        from greg.asks import human_work
        if human_work(manifest.function):
            raise CapabilityError(f"{manifest.capability_id}: {manifest.function} is work only a person may do; "
                                  "GREG asks for that person and observes the deliverable, and never registers "
                                  "software in their place")
        self.genomes.register(manifest.genome())
        self.manifests[manifest.capability_id] = manifest
        self.adapters[manifest.capability_id] = adapter
        self.state[manifest.capability_id] = state

    def set_state(self, capability_id: str, state: str) -> None:
        if capability_id not in self.manifests or state not in STATES:
            raise CapabilityError("unknown capability or state")
        self.state[capability_id] = state

    def usable(self, capability_id: str) -> tuple[bool, str]:
        if capability_id not in self.manifests:
            return False, "not registered"
        if self.state[capability_id] != "ATTACHED":
            return False, f"state {self.state[capability_id]}"
        return self.manifests[capability_id].available()

    def by_function(self, function: str) -> list[CapabilityManifest]:
        return [m for m in self.manifests.values() if m.function == function]

    def inventory(self) -> list[dict]:
        rows = []
        for cid, manifest in sorted(self.manifests.items()):
            ok, why = manifest.available()
            rows.append({"capability_id": cid, "function": manifest.function, "route": manifest.route,
                         "description": manifest.description, "inputs": manifest.inputs,
                         "outputs": manifest.outputs, "target_prefix": manifest.target_prefix,
                         "filesystem": manifest.filesystem,
                         "consequence_class": manifest.consequence_class, "state": self.state[cid],
                         "provider": manifest.provider, "health": "available" if ok else why,
                         "credentials": list(manifest.credentials), "network": manifest.network,
                         "strengthens": list(manifest.strengthens)})
        return rows


def installed_binary(name: str) -> str | None:
    """Locate an installed executable on the standard system path only."""
    found = shutil.which(name, path="/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin")
    return str(Path(found).resolve()) if found else None

# Seed-path cognition (#142 lineage): the static smallest-sufficient router over cortex.seed methods.
# Converged 2026-10-02: the canonical ``cognition.solve`` is the cortex 0.2.1 bridge registered by
# greg.cognition.catalog (#143/#140 lineage); this solver stays registered as the governed
# alternative ``cognition.seed.solve`` (benchmark twin and fallback), never as a second authority.
# ``cognition.status`` / ``cognition.settle`` keep their ids: they read and settle seed-path receipts.
from dataclasses import asdict as _profile_dict
from cortex.seed.contracts import CognitiveCapabilityProfile, METHODS, PROOFS

for _cid, _handler, _consequence, _inputs in (
    ('cognition.seed.solve', 'solve', 'read_only', {'problem': 'cognition/1'}),
    ('cognition.status', 'status', 'read_only', {'problem_id': 'str'}),
    ('cognition.settle', 'settle', 'internal_write', {'outcome_id': 'str', 'receipt_id': 'str',
        'tier': 'str', 'score': 'number|null', 'evidence_refs': 'list', 'supersedes': 'str|null', 'conditions': 'dict'}),
):
    STRENGTHENS[_cid] = ('eligibility', 'routing', 'proof', 'settlement')
    BUILTINS[_cid] = (_builtin(_cid, _cid, 'Bounded typed cognition with canonical authority and evidence',
        'internal', _consequence, 'cognition:', _inputs, {'receipt': 'dict'},
        strengthens=('eligibility', 'routing', 'proof', 'settlement'),
        tests=('tests/unit/test_greg_cognition_seed_path.py',),
        network='egress-allowlist' if _handler == 'solve' else 'none',
        egress_allowlist=('127.0.0.1',) if _handler == 'solve' else (),
        cognitive_profiles=tuple(_profile_dict(CognitiveCapabilityProfile(
            METHODS[k], k, PROOFS[k], 'bounded seed; availability checked per request'))
            for k in METHODS) if _handler == 'solve' else (),
        provenance={'source': 'greg/cognition/seed_path.py', 'intent': 'INTENT-2026-10-01-POLYINTELLIGENCE-SEED'}),
        _lazy('greg.cognition.seed_path', _handler))


# -- governed capability contract and readiness ladder (directive sections 32 and 26.A3; work unit MU-B) ---------------
#
# Section 32: "Every connected capability should expose a governed capability contract" and "Distinguish: KNOWN
# INSTALLED CREDENTIALLED GRANTED EXERCISED VERIFIED. Do not count raw number of tools as success." Both are
# projections of what the body already keeps: the manifest, its availability on this host, the secret broker's handle
# NAMES (never a value), the attachment state, the founder-signed mission light cones, the Gate receipts of missions
# and the separate appraiser's verdicts. Nothing here records, attaches, grants or opens a secret: a rung is evidence
# that exists, never a permission. Additive: the five Mission Control classes (classify_capability) are unchanged.

READINESS = ("KNOWN", "INSTALLED", "CREDENTIALLED", "GRANTED", "EXERCISED", "VERIFIED")
# What each rung needs, in the founder's words; shown beside the ladder so no rung reads as more than its evidence.
READINESS_RULES = {
    "KNOWN": "a validated manifest is in this body's capability catalog",
    "INSTALLED": "its route runs on this host now (platform, exact binaries, call-time check): health is 'available'",
    "CREDENTIALLED": "every credential handle it declares is held by this body's secret broker (names only; "
                     "a capability that declares none needs none)",
    "GRANTED": "it is ATTACHED on this body and a founder-signed mission light cone names it within its ceiling",
    "EXERCISED": "a mission used it and the Gate retained a receipt (an executed action or a sensor reading)",
    "VERIFIED": "a mission that used it closed and the separate appraiser recorded VERIFIED for that mission",
}
# Typed blocker per missing rung: kind, who must act, and the next move. It names an action; it grants none.
READINESS_BLOCKERS = {
    "INSTALLED": ("NOT_INSTALLED", "founder", "install what the health line names on this body, or run on a "
                                              "platform the manifest supports"),
    "CREDENTIALLED": ("MISSING_CREDENTIAL", "founder", "store each missing handle with `greg secret set <handle>`; "
                                                      "the value never enters the ledger or this view"),
    "GRANTED": ("NOT_GRANTED", "founder", "attach it (signed CAPABILITY_ATTACH) and sign a mission whose light cone "
                                         "names it"),
    "EXERCISED": ("NEVER_EXERCISED", "GREG", "a granted mission must use it; its Gate receipt is the evidence"),
    "VERIFIED": ("UNVERIFIED", "GREG", "a mission that used it must close and be appraised VERIFIED by the separate "
                                       "appraiser"),
}
# Section 32's field list, in its order, as the keys of one readable contract.
CONTRACT_FIELDS = ("id", "version", "provider", "function", "permissions", "inputs", "outputs", "credentials",
                   "targets", "network_access", "filesystem_access", "data_classes", "budget", "consequence_class",
                   "health", "failure_state", "provenance", "tests", "limitations", "attach", "detach", "rollback",
                   "authority_ceiling")
SUCCESS_RUNG = "VERIFIED"


def readiness_evidence(journal) -> dict:
    """Fold the retained journal into the evidence the ladder reads. ``journal`` needs only ``replay(prefix)``.

    cones: every founder-signed mission light cone (mission id, capability patterns, ceiling, horizon, and whether
    a founder LIFECYCLE command ended its mission: an ended mission's cone is history, never a live grant);
    exercised: capability id -> [(mission id, receipt hash)] from DONE actions and sensor readings with a receipt;
    verified: mission id -> the appraisal event id of its latest VERIFIED appraisal;
    failures: capability id -> the latest capability.state record while that state is QUARANTINED."""
    ended = {}                                 # mission id -> ABANDONED / SUPERSEDED by a founder LIFECYCLE command
    for e in journal.replay("mission.lifecycle"):
        if e.payload.get("state") in ("ABANDONED", "SUPERSEDED") and e.payload.get("mission_id"):
            ended[e.payload["mission_id"]] = e.payload["state"]
    cones = []
    for e in journal.replay("mission.registered"):
        spec = e.payload.get("spec") or {}
        cone = spec.get("light_cone") or {}
        mid = e.payload.get("mission_id") or spec.get("mission_id")
        cones.append({"mission_id": mid,
                      "capabilities": [str(pat) for pat in cone.get("capabilities") or []],
                      "ceiling": cone.get("max_consequence_class"), "horizon": cone.get("horizon"),
                      "ended": ended.get(mid)})
    exercised: dict = {}
    for e in journal.replay("mission.action"):
        p = e.payload
        if p.get("status") == "DONE" and p.get("receipt") and p.get("capability"):
            exercised.setdefault(p["capability"], []).append((p.get("mission_id"), p["receipt"]))
    for e in journal.replay("mission.observed"):
        p = e.payload
        if p.get("receipt") and p.get("capability"):
            exercised.setdefault(p["capability"], []).append((p.get("mission_id"), p["receipt"]))
    verified = {}
    for e in journal.replay("mission.appraised"):
        if e.payload.get("verdict") == "VERIFIED" and e.payload.get("mission_id"):
            verified[e.payload["mission_id"]] = e.event_id
    latest = {}
    for e in journal.replay("capability.state"):
        latest[e.payload.get("capability_id")] = e.payload
    failures = {cid: p for cid, p in latest.items() if p.get("state") == "QUARANTINED"}
    return {"cones": cones, "exercised": exercised, "verified": verified, "failures": failures}


def _within(consequence_class: str, ceiling) -> bool:
    return (ceiling in CONSEQUENCE_CLASSES and consequence_class in CONSEQUENCE_CLASSES
            and CONSEQUENCE_CLASSES.index(consequence_class) <= CONSEQUENCE_CLASSES.index(ceiling))


def _health(manifest: CapabilityManifest, health) -> str:
    if health is not None:
        return str(health)
    ok, why = manifest.available()
    return "available" if ok else why


def capability_readiness(manifest: CapabilityManifest, *, state: str, health: str | None = None,
                         held_handles=(), evidence: dict | None = None) -> dict:
    """The highest rung of READINESS this capability holds on evidence, every rung's own evidence, and a typed blocker
    for the first rung it lacks. Rungs are cumulative: a rung counts only above every rung below it, so a capability
    that ran once and is now detached reads CREDENTIALLED (with its EXERCISED evidence still listed, held False for
    the ladder only because the grant beneath it lapsed). ``held_handles`` are secret NAMES; no value is read."""
    from fnmatch import fnmatchcase
    from greg.lightcone import _instant
    evidence = evidence or {"cones": [], "exercised": {}, "verified": {}, "failures": {}}
    cid = manifest.capability_id
    health = _health(manifest, health)
    held = set(held_handles)
    missing = [h for h in manifest.credentials if h not in held]
    cones = [cone for cone in evidence.get("cones", []) if any(fnmatchcase(cid, pat) for pat in cone["capabilities"])
             and _within(manifest.consequence_class, cone["ceiling"])]
    from provenance.digests import utc_now
    live = []
    for cone in cones:
        if cone.get("ended"):                     # abandoned or superseded by the founder: the grant is withdrawn
            continue
        try:
            if _instant(cone["horizon"]) > utc_now():
                live.append(cone["mission_id"])
        except Exception:                      # an unreadable horizon is not a live grant
            pass
    exercises = list(evidence.get("exercised", {}).get(cid, []))
    used_in = sorted({m for m, _ in exercises if m})
    verified_in = sorted(m for m in used_in if m in evidence.get("verified", {}))
    raw = {
        "KNOWN": (True, f"manifest {manifest.digest()[:23]} from {manifest.provider}"),
        "INSTALLED": (health == "available", health),
        "CREDENTIALLED": (not missing, ("no credential declared" if not manifest.credentials else
                                        "handles held: " + ", ".join(manifest.credentials)) if not missing
                          else "handles not held: " + ", ".join(missing)),
        "GRANTED": (state == "ATTACHED" and bool(cones),
                    (f"state {state}; " if state != "ATTACHED" else "ATTACHED; ")
                    + (f"named by {len(cones)} signed light cone(s) ({', '.join(sorted({str(cone['mission_id']) for cone in cones})[:3])}), "
                       f"{len(live)} live (unexpired, not ended)" if cones else "no signed light cone names it")),
        "EXERCISED": (bool(exercises), f"{len(exercises)} receipt(s) in {len(used_in)} mission(s); latest "
                                       f"{exercises[-1][1]}" if exercises else "no retained receipt"),
        "VERIFIED": (bool(verified_in), "appraised VERIFIED: " + ", ".join(verified_in[:3]) if verified_in else
                     ("no mission that used it was appraised VERIFIED" if used_in else "never used in a mission")),
    }
    level, rungs = None, []
    for rung in READINESS:
        ok, why = raw[rung]
        counted = ok and (level == READINESS[READINESS.index(rung) - 1] if rung != "KNOWN" else True)
        if counted:
            level = rung
        rungs.append({"rung": rung, "evidence_present": ok, "counted": counted, "evidence": why})
    gap = next((r["rung"] for r in rungs if not r["counted"]), None)
    blocker = None
    if gap is not None:
        kind, actor, move = READINESS_BLOCKERS[gap]
        why = raw[gap][1]
        if not raw[gap][0]:
            if gap == "GRANTED" and state == "QUARANTINED":
                failure = evidence.get("failures", {}).get(cid, {})
                kind, move = "QUARANTINED", ("review the incident in Proof & Memory; re-attaching after recovery is "
                                             "your signed CAPABILITY_ATTACH")
                why = f"{why}{failure.get('why') or 'quarantined'} (incident {failure.get('incident') or 'unrecorded'})"
        else:                                   # its own evidence exists, but a rung beneath it is missing
            why = f"{why} (not counted while a rung below is missing)"
        blocker = {"rung": gap, "kind": kind, "who_acts": actor, "why": why, "next_move": move}
    return {"capability_id": cid, "readiness": level, "rungs": rungs, "blocker": blocker,
            "grant_live_in": sorted(map(str, live)), "rule": "cumulative; each rung computed from retained evidence"}


def readiness_summary(rows: list[dict]) -> dict:
    """Counts per rung, never a raw tool count as success. ``success`` is how many capabilities reached VERIFIED;
    registering more tools moves KNOWN only."""
    at = {r: 0 for r in READINESS}
    for row in rows:
        at[row["readiness"]] += 1
    at_least = {r: sum(at[x] for x in READINESS[i:]) for i, r in enumerate(READINESS)}
    return {"at": at, "at_least": at_least, "success": at_least[SUCCESS_RUNG], "success_rung": SUCCESS_RUNG,
            "rule": "success is capabilities VERIFIED on evidence; the number of tools known is not success"}


def capability_limitations(manifest: CapabilityManifest, health: str) -> list[str]:
    """What this capability cannot do or will not do, derived from its own declarations and this host. A manifest
    that records its own limitations (provenance 'limitations') has them listed first, verbatim."""
    own = manifest.provenance.get("limitations") if isinstance(manifest.provenance, dict) else None
    out = [str(x) for x in (own if isinstance(own, (list, tuple)) else [own] if own else [])]
    out.append(f"runs only on {'/'.join(manifest.platforms)}")
    if health != "available":
        out.append(f"unavailable on this body: {health}")
    out.append("touches only targets starting " + repr(manifest.target_prefix))
    out.append({"none": "no network access", "egress-allowlist": "network only to " + ", ".join(manifest.egress_allowlist),
                "target-host-only": f"network only to the host named by '{manifest.target_from}'",
                "signed-hosts": "network only to hosts a signed mission names"}.get(manifest.network, manifest.network))
    out.append(f"filesystem: {manifest.filesystem}")
    out.append(f"spends at most ${manifest.budget_ceiling_usd:g} per call" if manifest.budget_ceiling_usd
               else "spends no money")
    if not manifest.retry_safe:
        out.append("not retry-safe: an unknown outcome is reconciled by the founder, never blindly retried")
    if manifest.credentials:
        out.append("needs credential handle(s): " + ", ".join(manifest.credentials))
    out.append("fails as: " + ", ".join(manifest.genome().failure_modes))
    return out


def governed_contract(manifest: CapabilityManifest, *, state: str, health: str | None = None, held_handles=(),
                      failure: dict | None = None) -> dict:
    """Section 32's governed capability contract as one readable record, keyed by CONTRACT_FIELDS. Credential values
    are never read: only the handle names the manifest declares and whether the broker holds each one."""
    health = _health(manifest, health)
    genome = manifest.genome()
    held = set(held_handles)
    if state == "QUARANTINED":
        failure_state = {"state": "QUARANTINED", "why": (failure or {}).get("why") or "quarantined",
                         "incident": (failure or {}).get("incident"), "since": (failure or {}).get("at")}
    elif health != "available":
        failure_state = {"state": "UNAVAILABLE", "why": health}
    else:
        failure_state = {"state": "NONE", "why": "no recorded failure; available on this body"}
    contract = {
        "id": manifest.capability_id, "version": manifest.version, "provider": manifest.provider,
        "function": manifest.function,
        "permissions": {"state": state, "filesystem": manifest.filesystem, "network": manifest.network,
                        "target_prefix": manifest.target_prefix, "consequence_class": manifest.consequence_class,
                        "requires_human": genome.authority.requires_human},
        "inputs": manifest.inputs, "outputs": manifest.outputs,
        "credentials": [{"handle": h, "held": h in held} for h in manifest.credentials],
        "targets": manifest.target_prefix + "*",
        "network_access": {"mode": manifest.network, "egress_allowlist": list(manifest.egress_allowlist),
                           **({"target_from": manifest.target_from} if manifest.target_from else {})},
        "filesystem_access": manifest.filesystem, "data_classes": list(manifest.data_classes),
        "budget": {"ceiling_usd": manifest.budget_ceiling_usd}, "consequence_class": manifest.consequence_class,
        "health": health, "failure_state": failure_state, "provenance": dict(manifest.provenance),
        "tests": list(manifest.tests), "limitations": capability_limitations(manifest, health),
        "attach": manifest.attach, "detach": manifest.detach, "rollback": manifest.rollback,
        "authority_ceiling": {"max_consequence_class": genome.authority.max_consequence_class,
                              "budget_ceiling_usd": genome.authority.budget_ceiling_usd,
                              "requires_human": genome.authority.requires_human,
                              "grants": "none: a contract describes; only a signed mission or decision authorizes"},
    }
    if tuple(contract) != CONTRACT_FIELDS:      # a defect in this projection, never a half contract
        raise CapabilityError("governed contract fields drifted from CONTRACT_FIELDS")
    return contract
