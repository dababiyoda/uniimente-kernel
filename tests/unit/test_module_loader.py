"""Gap #13: the governed module loader, attacked one prohibition at a time.

FBO §4.4 names seven things no module may do. Each has a test below that tries
it and asserts the refusal, plus the property the whole design turns on: the
loader has no path to run a module's code (FOUNDER-RULING-2026-08-22 ruling 4).
"""
from __future__ import annotations

import ast
import inspect
from dataclasses import replace

import pytest

import loader as loader_module
from loader import LoaderRefused, ModuleLoader, ModuleManifest
from provenance.ledger import EvidenceLedger

ALFONSO = "Alfonso Lopez"
OPERATOR = "spiffe://uniimente.internal/kernel/operator"


def _manifest(**kw) -> ModuleManifest:
    base = dict(module_id="mod.audit", version="1.0.0", imports=("evidence",),
                exports=("audit_packet",), required_permissions=("ledger.read",),
                provided_capabilities=("proof.audit",), required_state=("cursor",),
                state_namespace="mod.audit", external_targets=(), budget_usd=1.0,
                time_limit_seconds=30.0, consequence_class="internal_write",
                health_signal="last_ok_at", shutdown_behavior="flush cursor")
    base.update(kw)
    return ModuleManifest(**base)


@pytest.fixture
def ledger():
    return EvidenceLedger("sha256:" + "0" * 64)


@pytest.fixture
def lo(ledger):
    lo = ModuleLoader(ledger)
    lo.install(_manifest(), operator=OPERATOR)
    return lo


def _events(ledger):
    return [r.payload["type"] for r in ledger.by_type("event")]


# ------------------------------------------------------------- the lifecycle
def test_a_capability_attaches_without_a_code_change(lo, ledger):
    """The sentence gap #13 ended on. A manifest is data; this is the whole path."""
    lo.attach("mod.audit", operator=OPERATOR)
    lo.activate("mod.audit", operator=OPERATOR, authorized_by=ALFONSO)
    assert lo.state_of("mod.audit") == "ACTIVE"
    assert _events(ledger)[-3:] == ["loader.install", "loader.attach", "loader.activate"]


def test_every_operation_is_ledgered_with_its_operator(lo, ledger):
    lo.attach("mod.audit", operator=OPERATOR)
    lo.pause("mod.audit", operator=OPERATOR)
    lo.detach("mod.audit", operator=OPERATOR)
    lo.archive("mod.audit", operator=OPERATOR)
    lo.restore("mod.audit", operator=OPERATOR)
    records = [r.payload for r in ledger.by_type("event")
               if r.payload["type"].startswith("loader.")]
    assert all(r["operator"] == OPERATOR for r in records)
    assert [r["type"] for r in records][-5:] == [
        "loader.attach", "loader.pause", "loader.detach", "loader.archive",
        "loader.restore"]


def test_an_invalid_transition_is_refused_and_recorded(lo, ledger):
    with pytest.raises(LoaderRefused, match="cannot activate from INSTALLED"):
        lo.activate("mod.audit", operator=OPERATOR, authorized_by=ALFONSO)
    assert _events(ledger)[-1] == "loader.activate_refused"
    assert lo.state_of("mod.audit") == "INSTALLED"


# ------------------------------------------------- 1. attach itself
def test_a_module_may_not_attach_itself(lo):
    with pytest.raises(LoaderRefused, match="may not attach itself"):
        lo.attach("mod.audit", operator="mod.audit")


def test_a_module_may_not_install_itself():
    with pytest.raises(LoaderRefused, match="may not install itself"):
        ModuleLoader().install(_manifest(), operator="mod.audit")


# ------------------------------------------------- 2. activate itself
def test_a_module_may_not_activate_itself(lo):
    lo.attach("mod.audit", operator=OPERATOR)
    with pytest.raises(LoaderRefused, match="may not activate itself"):
        lo.activate("mod.audit", operator="mod.audit", authorized_by=ALFONSO)


def test_a_module_may_not_be_its_own_authorizer(lo):
    lo.attach("mod.audit", operator=OPERATOR)
    with pytest.raises(LoaderRefused, match="may not authorize"):
        lo.activate("mod.audit", operator=OPERATOR, authorized_by="mod.audit")


def test_activation_needs_a_named_human_and_never_uniimente(lo):
    lo.attach("mod.audit", operator=OPERATOR)
    for who in (None, "", "   "):
        with pytest.raises(LoaderRefused, match="named human"):
            lo.activate("mod.audit", operator=OPERATOR, authorized_by=who)
    with pytest.raises(LoaderRefused, match="never creates authority"):
        lo.activate("mod.audit", operator=OPERATOR, authorized_by="UNIIMENTE")


# ------------------------------------------------- 3. widen its own authority
@pytest.mark.parametrize("change", [
    {"consequence_class": "external_contact", "external_targets": ("sandbox:x",)},
    {"budget_usd": 1000.0},
    {"time_limit_seconds": 3600.0},
    {"required_permissions": ("ledger.read", "ledger.write")},
])
def test_widening_needs_a_human(lo, change):
    wider = replace(_manifest(), **change)
    with pytest.raises(LoaderRefused, match="named human"):
        lo.amend(wider, operator=OPERATOR)
    lo.amend(wider, operator=OPERATOR, authorized_by=ALFONSO)
    assert lo.inspect("mod.audit")["manifest"]["consequence_class"] == wider.consequence_class


def test_a_module_may_not_widen_its_own_authority_even_with_a_human_name(lo):
    with pytest.raises(LoaderRefused, match="may not amend itself"):
        lo.amend(replace(_manifest(), budget_usd=1000.0), operator="mod.audit",
                 authorized_by=ALFONSO)


def test_narrowing_is_free(lo):
    lo.amend(replace(_manifest(), budget_usd=0.5, consequence_class="read_only"),
             operator=OPERATOR)
    assert lo.inspect("mod.audit")["manifest"]["budget_usd"] == 0.5


# ------------------------------------------------- 4. alter its own approvals
def test_dropping_requires_human_counts_as_widening(lo):
    lo.amend(replace(_manifest(), requires_human=True), operator=OPERATOR)
    with pytest.raises(LoaderRefused, match="named human"):
        lo.amend(replace(_manifest(), requires_human=False), operator=OPERATOR)


def test_financial_modules_must_require_a_human_at_all():
    with pytest.raises(LoaderRefused, match="must require a human"):
        ModuleLoader().install(_manifest(consequence_class="financial"), operator=OPERATOR)


# ------------------------------------------------- 5. prevent detachment
def test_a_module_cannot_veto_detachment(lo, ledger):
    lo._slots["mod.audit"].on_shutdown = lambda: False      # "no, don't"
    lo.attach("mod.audit", operator=OPERATOR)
    lo.activate("mod.audit", operator=OPERATOR, authorized_by=ALFONSO)
    lo.detach("mod.audit", operator=OPERATOR)
    assert lo.state_of("mod.audit") == "DETACHED"


# ------------------------------------------------- 6. hide its state
def test_export_returns_the_whole_namespace(lo):
    lo.put("mod.audit", "cursor", 41)
    lo.put("mod.audit", "_private", "still exported")
    exported = lo.export_state("mod.audit")
    assert exported == {"namespace": "mod.audit",
                        "data": {"cursor": 41, "_private": "still exported"}}


def test_state_cannot_be_imported_into_another_modules_namespace(lo):
    lo.install(_manifest(module_id="mod.other", state_namespace="mod.other"),
               operator=OPERATOR)
    lo.put("mod.audit", "cursor", 41)
    with pytest.raises(LoaderRefused, match="cannot be written"):
        lo.import_state("mod.other", lo.export_state("mod.audit"), operator=OPERATOR)


def test_two_modules_may_not_share_a_namespace(lo):
    with pytest.raises(LoaderRefused, match="is taken"):
        lo.install(_manifest(module_id="mod.squatter"), operator=OPERATOR)


# ------------------------------------------------- 7. resist shutdown
def test_a_shutdown_hook_that_raises_is_recorded_not_obeyed(lo, ledger):
    def refuse():
        raise RuntimeError("I will not stop")
    lo._slots["mod.audit"].on_shutdown = refuse
    lo.attach("mod.audit", operator=OPERATOR)
    outcome = lo.detach("mod.audit", operator=OPERATOR)
    assert lo.state_of("mod.audit") == "DETACHED"
    assert "I will not stop" in outcome["hook"]
    assert "I will not stop" in ledger.by_type("event")[-1].payload["shutdown_hook"]


# ------------------------------------------- versions: replace and rollback
def test_a_new_version_is_never_active_by_inheritance(lo):
    lo.attach("mod.audit", operator=OPERATOR)
    lo.activate("mod.audit", operator=OPERATOR, authorized_by=ALFONSO)
    lo.replace(replace(_manifest(), version="1.1.0"), operator=OPERATOR)
    assert lo.state_of("mod.audit") == "ATTACHED"


def test_rollback_returns_to_the_previous_declaration(lo):
    lo.replace(replace(_manifest(), version="1.1.0", budget_usd=0.1), operator=OPERATOR)
    with pytest.raises(LoaderRefused, match="named human"):
        lo.rollback("mod.audit", operator=OPERATOR)      # 0.1 -> 1.0 widens
    assert lo.rollback("mod.audit", operator=OPERATOR,
                       authorized_by=ALFONSO) == "1.0.0"
    with pytest.raises(LoaderRefused, match="no earlier version"):
        lo.rollback("mod.audit", operator=OPERATOR)


# --------------------------------------------------- shadow and compare
def test_shadow_disagreement_is_recorded_not_resolved(lo):
    lo.install(_manifest(module_id="mod.b", state_namespace="mod.b"), operator=OPERATOR)
    for m in ("mod.audit", "mod.b"):
        lo.attach(m, operator=OPERATOR)
        lo.shadow(m, operator=OPERATOR)
    for i, (a, b) in enumerate([(1, 1), (2, 3), (4, 4)]):
        lo.observe("mod.audit", {"v": a}, operator=OPERATOR)
        lo.observe("mod.b", {"v": b}, operator=OPERATOR)
    assert lo.compare("mod.audit", "mod.b", "v") == {
        "key": "v", "compared": 3, "disagreements": [1]}
    assert lo.state_of("mod.audit") == lo.state_of("mod.b") == "SHADOW"


# ------------------------------------------------------- manifest validity
@pytest.mark.parametrize("bad,why", [
    ({"legal_principal": "UNIIMENTE"}, "never a legal principal"),
    ({"consequence_class": "cosmic"}, "unknown consequence class"),
    ({"external_targets": ("https://x",)}, "cannot both be true"),
    ({"budget_usd": -1}, "may not be negative"),
    ({"time_limit_seconds": 0}, "must be positive"),
    ({"health_signal": ""}, "missing health_signal"),
])
def test_an_incomplete_or_contradictory_manifest_is_refused(bad, why):
    with pytest.raises(LoaderRefused, match=why):
        ModuleLoader().install(_manifest(**bad), operator=OPERATOR)


# ------------------------------------------------ the loader runs no code
def test_the_loader_has_no_path_to_run_a_modules_code():
    """Ruling 4: construction lives in capabilities/instantiate.py, behind the
    Gate. A loader that imported modules by name would be a second path."""
    source = inspect.getsource(loader_module)
    tree = ast.parse(source)
    imported = {n.module.split(".")[0] for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module}
    imported |= {a.name.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.Import) for a in n.names}
    for forbidden in ("importlib", "runpy", "subprocess", "socket", "http",
                      "urllib", "capabilities", "policy", "pkgutil"):
        assert forbidden not in imported, forbidden
    called = {n.func.id for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not called & {"exec", "eval", "__import__", "compile"}


# --------------------------------- the gate into capabilities/instantiate.py
def _registry():
    from capabilities.implementations import Implementation, ImplementationRegistry
    registry = ImplementationRegistry()
    registry.register(Implementation("mod.audit", "proof.audit",
                                     provider=lambda: object()))
    return registry


@pytest.mark.parametrize("state_ops", [
    (),                                  # INSTALLED
    ("attach",),                         # ATTACHED
    ("attach", "shadow"),                # SHADOW
])
def test_construction_refuses_a_module_that_is_not_active(state_ops):
    """ACTIVE is the loader's statement that a human authorised instantiation.

    `gate=object()` is deliberate: the refusal must happen before the Gate is
    ever reached, so a non-ACTIVE module never even produces a proposal.
    """
    from capabilities.instantiate import InstantiationRefused, instantiate
    lo = ModuleLoader()
    lo.install(_manifest(), operator=OPERATOR)
    for op in state_ops:
        getattr(lo, op)("mod.audit", operator=OPERATOR)
    with pytest.raises(InstantiationRefused, match="only an ACTIVE module"):
        instantiate(_registry(), "proof.audit", "mod.audit", gate=object(),
                    actor="mp-1", legal_principal="Alfonso Lopez", loader=lo)


def test_construction_refuses_a_module_the_loader_has_never_seen():
    from capabilities.instantiate import InstantiationRefused, instantiate
    with pytest.raises(InstantiationRefused, match="not installed"):
        instantiate(_registry(), "proof.audit", "mod.audit", gate=object(),
                    actor="mp-1", legal_principal="Alfonso Lopez",
                    loader=ModuleLoader())


def test_an_active_module_proceeds_to_the_gate():
    """Passing the loader check is not construction: the Gate still decides.
    A bare object() as the gate proves the loader let it through to that point."""
    from capabilities.instantiate import instantiate
    lo = ModuleLoader()
    lo.install(_manifest(), operator=OPERATOR)
    lo.attach("mod.audit", operator=OPERATOR)
    lo.activate("mod.audit", operator=OPERATOR, authorized_by=ALFONSO)
    with pytest.raises(AttributeError, match="run"):
        instantiate(_registry(), "proof.audit", "mod.audit", gate=object(),
                    actor="mp-1", legal_principal="Alfonso Lopez", loader=lo)


# --------------------------------------------------------- restart (2026-12-23)
def test_memory_returns_after_a_restart_and_permission_does_not(lo, ledger):
    lo.attach("mod.audit", operator=OPERATOR)
    lo.activate("mod.audit", operator=OPERATOR, authorized_by=ALFONSO)
    again = ModuleLoader.resume(ledger)
    assert again.inspect("mod.audit")["manifest"] == lo.inspect("mod.audit")["manifest"]
    assert again.state_of("mod.audit") == "PAUSED"
    assert ModuleLoader.resume(ledger).state_of("mod.audit") == "PAUSED"


def test_every_kind_of_change_replays_to_the_same_place(lo, ledger):
    lo.attach("mod.audit", operator=OPERATOR)
    lo.replace(replace(_manifest(), version="1.1.0", budget_usd=0.5), operator=OPERATOR)
    lo.replace(replace(_manifest(), version="1.2.0", budget_usd=0.5), operator=OPERATOR)
    lo.rollback("mod.audit", operator=OPERATOR)
    lo.shadow("mod.audit", operator=OPERATOR)
    with pytest.raises(LoaderRefused):
        lo.activate("mod.audit", operator=OPERATOR, authorized_by="UNIIMENTE")
    assert ModuleLoader.resume(ledger).inspect("mod.audit") == lo.inspect("mod.audit")
    lo.archive("mod.audit", operator=OPERATOR)
    assert ModuleLoader.resume(ledger).state_of("mod.audit") == "ARCHIVED"


def test_an_archived_module_cannot_be_relinked_by_a_new_version(lo):
    lo.archive("mod.audit", operator=OPERATOR)
    with pytest.raises(LoaderRefused, match="restore it first"):
        lo.replace(replace(_manifest(), version="2.0.0"), operator=OPERATOR)
    with pytest.raises(LoaderRefused, match="restore it first"):
        lo.rollback("mod.audit", operator=OPERATOR)


def test_a_new_version_does_not_link_an_unlinked_module(lo):
    lo.detach("mod.audit", operator=OPERATOR)
    lo.replace(replace(_manifest(), version="2.0.0"), operator=OPERATOR)
    assert lo.state_of("mod.audit") == "DETACHED"


def test_a_module_cannot_import_its_own_state_and_no_one_acts_unnamed(lo):
    with pytest.raises(LoaderRefused):
        lo.import_state("mod.audit", {"namespace": "mod.audit", "data": {}}, operator="mod.audit")
    for op in (lo.pause, lo.detach):
        with pytest.raises(LoaderRefused, match="named operator"):
            op("mod.audit", operator=" ")


def test_the_copied_vocabulary_matches_the_canonical_one():
    from capabilities.genome import CONSEQUENCE_CLASSES
    assert loader_module.CONSEQUENCE_CLASSES == CONSEQUENCE_CLASSES
