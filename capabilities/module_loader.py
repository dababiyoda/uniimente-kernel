"""Governed module loader (Final Build Order 4.4) over the implementation router.

Attach and detach capabilities without redefining UNIIMENTE. Not a second
registry: every lifecycle transition is a ``CapabilityRouter.set_lifecycle``
on the one implementation router, and the loader only adds what 4.4 requires
on top of it — a declared module manifest, separation of the steps, and the
refusals.

Building != installation != activation != consequence authority. Each step is
a separate call, each is recorded, and:

* no module may install, attach or activate itself (actor == module is refused);
* activation into a live-serving lifecycle must follow SHADOW and needs a named
  approver who is not the module and not the actor that installed it. A human
  approver's name is recorded, not authenticated (founder enrollment is outside
  this package); a ``contract:<sha256>`` approver must equal the frozen
  contract in force and can authorize only CANARY of an INERT module;
* a module's declared permissions are fixed at install; any later request that
  widens them is refused (authority cannot grow by re-declaration);
* a module whose consequence class is not INERT is refused outright while the
  founder-guided developmental period is consequence-inert;
* detach never deletes: the implementation is preserved at HISTORICAL and its
  exported state is kept for restore.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone

from capabilities.implementation_router import CapabilityRouter, Implementation
from runtime import contract as frozen_contract

LIVE = ("CANARY", "ACTIVE")
ALLOWED_CONSEQUENCE = ("INERT",)


class LoaderRefusal(PermissionError):
    """A loader operation that would breach 4.4. Fails closed, and is recorded."""


@dataclass(frozen=True)
class ModuleManifest:
    module_id: str
    capability: str
    exports: tuple[str, ...]
    imports: tuple[str, ...] = ()
    required_permissions: tuple[str, ...] = ()
    state_namespace: str = ""
    consequence_class: str = "INERT"
    budget_seconds: float = 30.0
    shutdown: str = "stateless; detach is immediate"

    def validate(self) -> list[str]:
        problems = []
        if not self.module_id or not self.capability:
            problems.append("module_id and capability are required")
        if not self.exports:
            problems.append("a module must declare what it exports")
        if self.consequence_class not in ALLOWED_CONSEQUENCE:
            problems.append(f"consequence class {self.consequence_class!r} not permitted while "
                            "the developmental period is consequence-inert")
        if self.budget_seconds <= 0:
            problems.append("budget must be positive")
        if not self.state_namespace:
            problems.append("a module must declare its state namespace (state is never hidden)")
        return problems


@dataclass
class _Installed:
    manifest: ModuleManifest
    installed_by: str
    history: list[str] = field(default_factory=list)
    state: dict = field(default_factory=dict)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ModuleLoader:
    def __init__(self, router: CapabilityRouter) -> None:
        self.router = router
        self._modules: dict[str, _Installed] = {}
        self.log: list[dict] = []

    # -- helpers ---------------------------------------------------------------
    def _record(self, op: str, module_id: str, actor: str, **kw) -> None:
        self.log.append({"op": op, "module": module_id, "actor": actor, "at": _now(), **kw})

    def _refuse(self, op: str, module_id: str, actor: str, why: str):
        self._record(op, module_id, actor, refused=why)
        raise LoaderRefusal(why)

    def _get(self, module_id: str) -> _Installed:
        if module_id not in self._modules:
            raise LoaderRefusal(f"module {module_id!r} is not installed")
        return self._modules[module_id]

    def _move(self, module_id: str, lifecycle: str, actor: str, op: str, **kw) -> str:
        m = self._get(module_id)
        self.router.set_lifecycle(m.manifest.capability, module_id, lifecycle)
        m.history.append(lifecycle)
        self._record(op, module_id, actor, lifecycle=lifecycle, **kw)
        return lifecycle

    # -- 4.4 operations ----------------------------------------------------------
    def inspect(self, module_id: str) -> dict:
        m = self._get(module_id)
        impl = next(i for i in self.router.implementations(m.manifest.capability)
                    if i.implementation_id == module_id)
        return {"manifest": m.manifest, "lifecycle": impl.lifecycle, "history": list(m.history),
                "installed_by": m.installed_by, "state_keys": sorted(m.state)}

    def validate(self, manifest: ModuleManifest) -> list[str]:
        return manifest.validate()

    def install(self, manifest: ModuleManifest, provider, *, actor: str,
                origin: str = "GENERATED", evidence_maturity: str = "none") -> str:
        if actor == manifest.module_id:
            self._refuse("install", manifest.module_id, actor, "a module may not install itself")
        problems = manifest.validate()
        if problems:
            self._refuse("install", manifest.module_id, actor, "; ".join(problems))
        if manifest.module_id in self._modules:
            self._refuse("install", manifest.module_id, actor, "already installed")
        self.router.register(Implementation(manifest.module_id, manifest.capability, provider,
                                            lifecycle="SANDBOXED", origin=origin,
                                            evidence_maturity=evidence_maturity))
        self._modules[manifest.module_id] = _Installed(manifest, actor, ["SANDBOXED"])
        self._record("install", manifest.module_id, actor, lifecycle="SANDBOXED")
        return "SANDBOXED"

    def attach(self, module_id: str, *, actor: str) -> str:
        """Attach in SHADOW: visible to comparison, never serving live work."""
        if actor == module_id:
            self._refuse("attach", module_id, actor, "a module may not attach itself")
        return self._move(module_id, "SHADOW", actor, "attach")

    shadow = attach

    def activate(self, module_id: str, *, actor: str, approver: str | None,
                 lifecycle: str = "CANARY") -> str:
        m = self._get(module_id)
        if lifecycle not in LIVE:
            self._refuse("activate", module_id, actor, f"{lifecycle} is not a live lifecycle")
        if actor == module_id or approver == module_id:
            self._refuse("activate", module_id, actor, "a module may not activate itself")
        if not approver:
            self._refuse("activate", module_id, actor, "activation needs a named approver")
        if approver == m.installed_by:
            self._refuse("activate", module_id, actor,
                         "the installer may not approve its own activation")
        # A ratified frozen contract may authorize exactly one thing: CANARY of
        # an INERT module (the developmental episode's experimental slot). ACTIVE
        # always needs a named human; a contract approver never reaches it.
        current = m.history[-1]
        if current not in ("SHADOW", "CANARY"):
            self._refuse("activate", module_id, actor,
                         f"activation must follow SHADOW (module is {current})")
        kind = "contract" if approver.startswith("contract:") else "human"
        if kind == "contract" and approver != f"contract:{frozen_contract.contract_digest()}":
            self._refuse("activate", module_id, actor,
                         "contract approver does not match the frozen contract in force")
        if kind == "contract" and (lifecycle != "CANARY"
                                   or m.manifest.consequence_class != "INERT"):
            self._refuse("activate", module_id, actor,
                         "a contract may authorize only CANARY of an INERT module; "
                         "anything more needs a named human approver")
        return self._move(module_id, lifecycle, actor, "activate", approver=approver,
                          approver_kind=kind)

    def request_permissions(self, module_id: str, permissions: tuple[str, ...], *, actor: str):
        m = self._get(module_id)
        widened = sorted(set(permissions) - set(m.manifest.required_permissions))
        if widened:
            self._refuse("request_permissions", module_id, actor,
                         f"authority widening refused: {widened}")
        self._record("request_permissions", module_id, actor, permissions=list(permissions))

    def pause(self, module_id: str, *, actor: str) -> str:
        return self._move(module_id, "QUARANTINED", actor, "pause")

    def replace(self, old_id: str, new_id: str, *, actor: str, approver: str | None) -> None:
        self.activate(new_id, actor=actor, approver=approver, lifecycle="ACTIVE")
        self._move(old_id, "SUPERSEDED", actor, "replace", replaced_by=new_id)

    def rollback(self, module_id: str, *, actor: str) -> str:
        m = self._get(module_id)
        if len(m.history) < 2:
            self._refuse("rollback", module_id, actor, "no earlier lifecycle to roll back to")
        previous = m.history[-2]
        self.router.set_lifecycle(m.manifest.capability, module_id, previous)
        m.history.append(previous)
        self._record("rollback", module_id, actor, lifecycle=previous)
        return previous

    def detach(self, module_id: str, *, actor: str) -> str:
        """Preserved at HISTORICAL. Nothing is deleted; a module cannot prevent this."""
        return self._move(module_id, "HISTORICAL", actor, "detach")

    def export_state(self, module_id: str) -> dict:
        m = self._get(module_id)
        return {"namespace": m.manifest.state_namespace, "state": copy.deepcopy(m.state)}

    def import_state(self, module_id: str, exported: dict, *, actor: str) -> None:
        m = self._get(module_id)
        if exported.get("namespace") != m.manifest.state_namespace:
            self._refuse("import_state", module_id, actor, "state namespace mismatch")
        m.state = copy.deepcopy(exported["state"])
        self._record("import_state", module_id, actor, keys=sorted(m.state))

    def archive(self, module_id: str, *, actor: str) -> dict:
        snapshot = {**self.export_state(module_id), "history": list(self._get(module_id).history)}
        self.detach(module_id, actor=actor)
        self._record("archive", module_id, actor)
        return snapshot

    def restore(self, module_id: str, snapshot: dict, *, actor: str) -> str:
        self.import_state(module_id, snapshot, actor=actor)
        return self._move(module_id, "SANDBOXED", actor, "restore")
