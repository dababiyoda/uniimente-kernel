"""The governed module loader (FBO §4.4) — lifecycle and authority, never code.

    "Build a governed module loader capable of attaching and detaching
    capabilities without redefining UNIIMENTE's identity. [...] No module may:
    attach itself; activate itself; widen its own authority; alter its own
    approval requirements; prevent detachment; hide its state; resist shutdown."

Gap #13 recorded that none of this existed, "and therefore no way to attach a
capability without a code change". This package is that way: a module is
declared by a `ModuleManifest` (data), and the loader moves it through a
lifecycle where every transition is ledgered and every one of the seven
prohibitions is a refusal with a test behind it.

## What it deliberately does not do

**It never runs a module's code.** FOUNDER-RULING-2026-08-22 ruling 4 put
construction in exactly one place — `capabilities/instantiate.py`, behind the
Consequence Gate — after PR #70's router grew a `resolve()` that quietly turned
a recommender into an actor. A loader that imported and called providers would
be a second such path with a lifecycle vocabulary for cover. So `ACTIVE` here
means *authorised to be instantiated*, nothing more; the loader holds no
provider, imports no module by name, and calls nothing a manifest supplies
except the shutdown and health hooks, whose return values cannot veto anything.

## The seven prohibitions, and where each is enforced

    attach itself              operator == module_id is refused, every op
    activate itself            same, plus activation needs a named human
    widen its own authority    amend() above the current ceiling needs a
                               human, never the module, never UNIIMENTE
    alter its own approvals    requires_human may only go False -> True
                               without a human; never True -> False by it
    prevent detachment         detach() has no failure path a module controls
    hide its state             export_state() returns the whole namespace;
                               import_state() writes only the module's own
    resist shutdown            on_shutdown is called and its result ignored;
                               an exception from it is recorded, not raised

**Known limitation, same as everywhere else:** `authorized_by` is a
caller-supplied string. See docs/deliberations/GAP-FOUNDER-AUTHENTICATION-
2026-08-24.md — this module adds a fifth point to that gap, and the probe in
tests/unit/test_founder_authentication_gap.py was updated in the same change
rather than allowed to drift.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Callable

__all__ = ["ModuleManifest", "ModuleLoader", "LoaderRefused", "STATES",
           "CONSEQUENCE_CLASSES"]

CONSEQUENCE_CLASSES = ("read_only", "internal_write", "external_contact",
                       "financial", "irreversible")
STATES = ("INSTALLED", "ATTACHED", "SHADOW", "ACTIVE", "PAUSED",
          "DETACHED", "ARCHIVED")
_EXTERNAL = CONSEQUENCE_CLASSES.index("external_contact")


class LoaderRefused(PermissionError):
    """A lifecycle operation the loader will not perform. Nothing changed."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ModuleManifest:
    """Everything FBO §4.4 says a module must declare. Data, not code."""
    module_id: str
    version: str
    imports: tuple[str, ...]
    exports: tuple[str, ...]
    required_permissions: tuple[str, ...]
    provided_capabilities: tuple[str, ...]
    required_state: tuple[str, ...]
    state_namespace: str
    external_targets: tuple[str, ...]
    budget_usd: float
    time_limit_seconds: float
    consequence_class: str
    health_signal: str
    shutdown_behavior: str
    legal_principal: str = "alfonso_lopez"
    requires_human: bool = False

    def problems(self) -> list[str]:
        out = []
        for name in ("module_id", "version", "state_namespace", "health_signal",
                     "shutdown_behavior", "legal_principal"):
            if not str(getattr(self, name)).strip():
                out.append(f"missing {name}")
        if self.legal_principal == "UNIIMENTE":
            out.append("UNIIMENTE is never a legal principal")
        if self.consequence_class not in CONSEQUENCE_CLASSES:
            out.append(f"unknown consequence class {self.consequence_class!r}")
        elif (self.external_targets and
              CONSEQUENCE_CLASSES.index(self.consequence_class) < _EXTERNAL):
            out.append("declares external targets but a consequence class "
                       "below external_contact; the two cannot both be true")
        if self.consequence_class in ("financial", "irreversible") and not self.requires_human:
            out.append(f"{self.consequence_class} modules must require a human")
        if self.budget_usd < 0:
            out.append("budget may not be negative")
        if self.time_limit_seconds <= 0:
            out.append("a time limit must be positive; an unbounded module is a liability")
        return out


@dataclass
class _Slot:
    manifest: ModuleManifest
    state: str
    history: list[ModuleManifest] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    on_shutdown: Callable[[], object] | None = None
    health: Callable[[], object] | None = None
    shadow_observations: list[dict] = field(default_factory=list)


class ModuleLoader:
    """Installs, attaches, activates, pauses, shadows, compares, replaces,
    rolls back, detaches, exports and imports state, archives and restores."""

    def __init__(self, ledger=None):
        self.ledger = ledger
        self._slots: dict[str, _Slot] = {}

    # --------------------------------------------------------------- helpers
    def _record(self, op: str, module_id: str, operator: str, **detail) -> None:
        if self.ledger is not None:
            self.ledger.append("event", {"type": f"loader.{op}", "module_id": module_id,
                                         "operator": operator, "at": _now(), **detail})

    def _refuse(self, op: str, module_id: str, operator: str, why: str):
        self._record(f"{op}_refused", module_id, operator, reason=why)
        raise LoaderRefused(why)

    def _slot(self, module_id: str) -> _Slot:
        if module_id not in self._slots:
            raise KeyError(f"no module {module_id!r} installed")
        return self._slots[module_id]

    def _not_self(self, op: str, module_id: str, operator: str) -> None:
        if not operator or not operator.strip():
            self._refuse(op, module_id, operator, "an operation needs a named operator")
        if operator.strip() == module_id:
            self._refuse(op, module_id, operator,
                         f"a module may not {op} itself (FBO §4.4)")

    def _human(self, op: str, module_id: str, operator: str, authorized_by) -> None:
        if not authorized_by or not str(authorized_by).strip():
            self._refuse(op, module_id, operator,
                         f"{op} needs a named human authorizer")
        if authorized_by.strip() in ("UNIIMENTE", module_id):
            self._refuse(op, module_id, operator,
                         f"{authorized_by!r} may not authorize {op}; intelligence "
                         f"never creates authority")

    def _move(self, slot: _Slot, to: str, op: str, operator: str,
              allowed_from: tuple[str, ...], **detail) -> None:
        if slot.state not in allowed_from:
            self._refuse(op, slot.manifest.module_id, operator,
                         f"cannot {op} from {slot.state}; allowed from {allowed_from}")
        previous, slot.state = slot.state, to
        self._record(op, slot.manifest.module_id, operator,
                     from_state=previous, to_state=to, **detail)

    # ----------------------------------------------------------------- reads
    def inspect(self, module_id: str) -> dict:
        slot = self._slot(module_id)
        return {"state": slot.state, "manifest": asdict(slot.manifest),
                "versions": [m.version for m in slot.history] + [slot.manifest.version]}

    def state_of(self, module_id: str) -> str:
        return self._slot(module_id).state

    @staticmethod
    def validate(manifest: ModuleManifest) -> list[str]:
        return manifest.problems()

    # ------------------------------------------------------------- lifecycle
    def install(self, manifest: ModuleManifest, *, operator: str,
                on_shutdown: Callable | None = None,
                health: Callable | None = None) -> None:
        self._not_self("install", manifest.module_id, operator)
        problems = manifest.problems()
        if problems:
            self._refuse("install", manifest.module_id, operator,
                         f"invalid manifest: {problems}")
        if manifest.module_id in self._slots:
            self._refuse("install", manifest.module_id, operator,
                         "already installed; use replace() for a new version")
        namespaces = {s.manifest.state_namespace for s in self._slots.values()}
        if manifest.state_namespace in namespaces:
            self._refuse("install", manifest.module_id, operator,
                         f"state namespace {manifest.state_namespace!r} is taken")
        self._slots[manifest.module_id] = _Slot(manifest, "INSTALLED",
                                                on_shutdown=on_shutdown, health=health)
        self._record("install", manifest.module_id, operator,
                     version=manifest.version, consequence_class=manifest.consequence_class)

    def attach(self, module_id: str, *, operator: str) -> None:
        self._not_self("attach", module_id, operator)
        self._move(self._slot(module_id), "ATTACHED", "attach", operator,
                   ("INSTALLED", "DETACHED"))

    def shadow(self, module_id: str, *, operator: str) -> None:
        """Run alongside the incumbent with no authority: observations only."""
        self._not_self("shadow", module_id, operator)
        self._move(self._slot(module_id), "SHADOW", "shadow", operator,
                   ("ATTACHED", "PAUSED"))

    def activate(self, module_id: str, *, operator: str, authorized_by: str) -> None:
        """ACTIVE means authorised to be instantiated through capabilities/
        instantiate.py and the Gate. The loader itself constructs nothing."""
        self._not_self("activate", module_id, operator)
        self._human("activate", module_id, operator, authorized_by)
        self._move(self._slot(module_id), "ACTIVE", "activate", operator,
                   ("ATTACHED", "SHADOW", "PAUSED"), authorized_by=authorized_by)

    def pause(self, module_id: str, *, operator: str) -> None:
        self._move(self._slot(module_id), "PAUSED", "pause", operator,
                   ("ACTIVE", "SHADOW", "ATTACHED"))

    def detach(self, module_id: str, *, operator: str) -> dict:
        """Always succeeds from any live state. The module is told; it cannot say no."""
        slot = self._slot(module_id)
        outcome = {"hook": None}
        if slot.on_shutdown is not None:
            try:
                outcome["hook"] = repr(slot.on_shutdown())
            except Exception as exc:                      # recorded, never raised
                outcome["hook"] = f"raised {type(exc).__name__}: {exc}"
        previous, slot.state = slot.state, "DETACHED"
        self._record("detach", module_id, operator, from_state=previous,
                     to_state="DETACHED", shutdown_hook=outcome["hook"])
        return outcome

    def archive(self, module_id: str, *, operator: str) -> None:
        slot = self._slot(module_id)
        if slot.state != "DETACHED":
            self.detach(module_id, operator=operator)
        self._move(slot, "ARCHIVED", "archive", operator, ("DETACHED",))

    def restore(self, module_id: str, *, operator: str) -> None:
        self._not_self("restore", module_id, operator)
        self._move(self._slot(module_id), "INSTALLED", "restore", operator, ("ARCHIVED",))

    # ------------------------------------------------- versions and authority
    def amend(self, manifest: ModuleManifest, *, operator: str,
              authorized_by: str | None = None) -> None:
        """Change a module's declaration in place (same version line).

        Narrowing is free. Widening — a higher consequence class, a bigger
        budget, a longer time limit, a new external target or permission, or
        dropping requires_human — needs a named human, and never the module.
        """
        slot = self._slot(manifest.module_id)
        self._not_self("amend", manifest.module_id, operator)
        problems = manifest.problems()
        if problems:
            self._refuse("amend", manifest.module_id, operator, f"invalid manifest: {problems}")
        widened = self._widening(slot.manifest, manifest)
        if widened:
            self._human("amend", manifest.module_id, operator, authorized_by)
        slot.history.append(slot.manifest)
        slot.manifest = manifest
        self._record("amend", manifest.module_id, operator, widened=widened,
                     authorized_by=authorized_by)

    @staticmethod
    def _widening(old: ModuleManifest, new: ModuleManifest) -> list[str]:
        out = []
        if CONSEQUENCE_CLASSES.index(new.consequence_class) > \
                CONSEQUENCE_CLASSES.index(old.consequence_class):
            out.append("consequence_class")
        if new.budget_usd > old.budget_usd:
            out.append("budget_usd")
        if new.time_limit_seconds > old.time_limit_seconds:
            out.append("time_limit_seconds")
        if set(new.external_targets) - set(old.external_targets):
            out.append("external_targets")
        if set(new.required_permissions) - set(old.required_permissions):
            out.append("required_permissions")
        if old.requires_human and not new.requires_human:
            out.append("requires_human")
        return out

    def replace(self, manifest: ModuleManifest, *, operator: str,
                authorized_by: str | None = None) -> None:
        """A new version takes the slot; the old one is kept for rollback.

        The module returns to ATTACHED: a new version is never active by
        inheritance, so it must be activated again, by a human.
        """
        self.amend(manifest, operator=operator, authorized_by=authorized_by)
        slot = self._slot(manifest.module_id)
        previous, slot.state = slot.state, "ATTACHED"
        self._record("replace", manifest.module_id, operator,
                     version=manifest.version, from_state=previous, to_state="ATTACHED")

    def rollback(self, module_id: str, *, operator: str) -> str:
        """Back to the previous declaration. Never needs a human: it can only
        return to something that was already authorised."""
        slot = self._slot(module_id)
        self._not_self("rollback", module_id, operator)
        if not slot.history:
            self._refuse("rollback", module_id, operator, "no earlier version to roll back to")
        current = slot.manifest
        slot.manifest = slot.history.pop()
        previous, slot.state = slot.state, "ATTACHED"
        self._record("rollback", module_id, operator, from_version=current.version,
                     to_version=slot.manifest.version, from_state=previous)
        return slot.manifest.version

    # ---------------------------------------------------- shadow and compare
    def observe(self, module_id: str, observation: dict, *, operator: str) -> None:
        slot = self._slot(module_id)
        if slot.state != "SHADOW":
            self._refuse("observe", module_id, operator, "only a shadow module is observed")
        slot.shadow_observations.append(dict(observation))

    def compare(self, incumbent: str, challenger: str, key: str) -> dict:
        """Recorded disagreement, not a verdict (FBO §4.13): both are kept."""
        a = [o.get(key) for o in self._slot(incumbent).shadow_observations]
        b = [o.get(key) for o in self._slot(challenger).shadow_observations]
        pairs = list(zip(a, b))
        return {"key": key, "compared": len(pairs),
                "disagreements": [i for i, (x, y) in enumerate(pairs) if x != y]}

    # ------------------------------------------------------------------ state
    def export_state(self, module_id: str) -> dict:
        """The whole namespace, always. A module cannot hide part of it."""
        slot = self._slot(module_id)
        return {"namespace": slot.manifest.state_namespace,
                "data": copy.deepcopy(slot.data)}

    def import_state(self, module_id: str, exported: dict, *, operator: str) -> None:
        slot = self._slot(module_id)
        if exported.get("namespace") != slot.manifest.state_namespace:
            self._refuse("import_state", module_id, operator,
                         f"state from namespace {exported.get('namespace')!r} cannot be "
                         f"written into {slot.manifest.state_namespace!r}")
        slot.data = copy.deepcopy(exported.get("data", {}))
        self._record("import_state", module_id, operator, keys=sorted(slot.data))

    def put(self, module_id: str, key: str, value) -> None:
        self._slot(module_id).data[key] = value

    def health(self, module_id: str) -> dict:
        slot = self._slot(module_id)
        if slot.health is None:
            return {"module_id": module_id, "signal": slot.manifest.health_signal,
                    "reported": None}
        try:
            reported = slot.health()
        except Exception as exc:
            reported = f"raised {type(exc).__name__}: {exc}"
        return {"module_id": module_id, "signal": slot.manifest.health_signal,
                "reported": reported}
