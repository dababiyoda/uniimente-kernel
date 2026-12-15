"""The six nervous-system components (Final Build Order 4.4, 4.5, 4.6, 4.9, 4.10, 4.15).

Each test pairs the working behaviour with a negative control that must FAIL:
a refusal that never fires is indistinguishable from a refusal that cannot.
"""
from __future__ import annotations

import multiprocessing
import os

import pytest

from capabilities.discovery import CapabilityDiscovery
from capabilities.genome import AuthorityEnvelope, CapabilityGenome, GenomeRegistry
from capabilities.implementation_router import CapabilityRouter, Implementation
from capabilities.module_loader import LoaderRefusal, ModuleLoader, ModuleManifest
from events.spine import Event, EventSpine
from events.transport import MemoryTransport, SqliteTransport, relay_into_spine
from memory.knowledge_graph import KnowledgeGraph
from memory.state_fabric import StateFabric
from provenance.ledger import EvidenceLedger
from provenance.versioning import ObjectStore, VersioningError

KERNEL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ORGANS = os.path.join(KERNEL, "organs")


def _event(n=0, **kw):
    return Event(type="test.fact", source="spiffe://uniimente.internal/organ/kernel",
                 actor="tester", payload={"n": n}, legal_principal="alfonso_lopez", **kw)


# --- 4.9 transport --------------------------------------------------------------

def test_transport_is_idempotent_and_at_least_once_into_the_spine():
    t = MemoryTransport()
    e = _event(1)
    assert t.publish(e, "t") is True and t.publish(e, "t") is False   # idempotent publish
    spine = EventSpine(EvidenceLedger("h"))
    assert relay_into_spine(t, "wmi", "t", spine)["acked"] == 1
    assert relay_into_spine(t, "wmi", "t", spine)["acked"] == 0      # inbox: never twice
    assert [x.event_id for x in spine.replay("test.")] == [e.event_id]
    assert relay_into_spine(t, "daleobanks", "t", EventSpine(EvidenceLedger("h")))["acked"] == 1


def test_transport_dead_letters_instead_of_dropping():
    t = MemoryTransport(max_attempts=2)
    t.publish(_event(), "t")

    def boom(_):
        raise RuntimeError("consumer down")
    assert t.consume("c", "t", boom)["dead_lettered"] == 0
    assert t.consume("c", "t", boom)["dead_lettered"] == 1
    assert t.dead_letters("c")[0]["attempts"] == 2 and "consumer down" in t.dead_letters("c")[0]["error"]
    assert t.consume("c", "t", lambda e: None)["acked"] == 0          # dead stays dead, visible


def test_transport_refuses_an_invalid_envelope():
    with pytest.raises(Exception):
        MemoryTransport().publish(_event(legal_principal="UNIIMENTE"), "t")


def _child_publish(path, ids):
    t = SqliteTransport(path)
    for i in ids:
        t.publish(_event(i, event_id=f"e{i}"), "cross")


def test_transport_crosses_processes(tmp_path):
    path = str(tmp_path / "bus.sqlite")
    SqliteTransport(path).close()
    p = multiprocessing.get_context("spawn").Process(target=_child_publish, args=(path, [1, 2, 3]))
    p.start(); p.join(30)
    assert p.exitcode == 0
    seen = []
    assert SqliteTransport(path).consume("kernel", "cross", lambda e: seen.append(e.payload["n"]))["acked"] == 3
    assert seen == [1, 2, 3]


# --- 4.4 module loader ----------------------------------------------------------

def _loader():
    router = CapabilityRouter()
    loader = ModuleLoader(router)
    m = ModuleManifest("mod.a", "cap.x", exports=("run",), required_permissions=("read:x",),
                       state_namespace="mod.a")
    loader.install(m, lambda: "impl", actor="builder")
    return router, loader


def test_loader_lifecycle_is_stepwise_and_preserving():
    router, loader = _loader()
    assert loader.attach("mod.a", actor="operator") == "SHADOW"
    assert loader.activate("mod.a", actor="operator", approver="alfonso_lopez") == "CANARY"
    assert loader.rollback("mod.a", actor="operator") == "SHADOW"
    assert loader.detach("mod.a", actor="operator") == "HISTORICAL"
    assert [i.lifecycle for i in router.implementations("cap.x")] == ["HISTORICAL"]   # not deleted
    snap = loader.archive("mod.a", actor="operator")
    assert loader.restore("mod.a", snap, actor="operator") == "SANDBOXED"


def test_a_ratified_contract_authorizes_inert_canary_and_nothing_more():
    _, loader = _loader()
    from runtime import contract
    ratified = f"contract:{contract.contract_digest()}"
    with pytest.raises(LoaderRefusal):
        loader.activate("mod.a", actor="episode", approver=ratified)        # skipped SHADOW
    loader.attach("mod.a", actor="episode")
    with pytest.raises(LoaderRefusal):
        loader.activate("mod.a", actor="episode", approver="contract:forged")
    assert loader.activate("mod.a", actor="episode", approver=ratified) == "CANARY"
    assert loader.log[-1]["approver_kind"] == "contract"
    with pytest.raises(LoaderRefusal):
        loader.activate("mod.a", actor="episode", approver=ratified, lifecycle="ACTIVE")


@pytest.mark.parametrize("attempt", ["self_attach", "self_activate", "no_approver",
                                     "installer_approves", "widen_authority", "not_inert"])
def test_loader_refusals_fire(attempt):
    router, loader = _loader()
    if attempt != "self_attach":
        loader.attach("mod.a", actor="operator")
    with pytest.raises(LoaderRefusal):
        if attempt == "self_attach":
            loader.attach("mod.a", actor="mod.a")
        elif attempt == "self_activate":
            loader.activate("mod.a", actor="operator", approver="mod.a")
        elif attempt == "no_approver":
            loader.activate("mod.a", actor="operator", approver=None)
        elif attempt == "installer_approves":
            loader.activate("mod.a", actor="operator", approver="builder")
        elif attempt == "widen_authority":
            loader.request_permissions("mod.a", ("read:x", "spend:money"), actor="mod.a")
        else:
            loader.install(ModuleManifest("mod.b", "cap.x", exports=("run",), state_namespace="b",
                                          consequence_class="external"), lambda: 1, actor="builder")
    assert loader.log[-1]["refused"]                       # every refusal is recorded
    assert all(i.lifecycle in ("SANDBOXED", "SHADOW") for i in router.implementations("cap.x"))


# --- 4.5 object versioning ------------------------------------------------------

def test_versions_never_overwrite_and_rollback_is_a_new_version(tmp_path):
    s = ObjectStore(str(tmp_path / "objects"))
    v1 = s.commit("policy", "spend", "limit: 0\n", reason="initial", author="alfonso_lopez",
                  expected_head=None)
    v2 = s.commit("policy", "spend", "limit: 10\n", reason="raise", author="alfonso_lopez",
                  evidence=("ledger:abc",), expected_head=v1)
    v3 = s.rollback("policy", "spend", v1, reason="too early", author="alfonso_lopez")
    hist = s.history("policy", "spend")
    assert [v.sha for v in hist] == [v3, v2, v1]
    assert s.read(v3) == s.read(v1) and v3 != v1
    assert hist[0].rollback_target == v2 and hist[1].evidence == ("ledger:abc",)
    assert "+limit: 10" in s.diff(v1, v2) and s.verify()


def test_versioning_refuses_a_stale_head_and_a_foreign_rollback(tmp_path):
    s = ObjectStore(str(tmp_path / "objects"))
    v1 = s.commit("policy", "a", "x", reason="r", author="a", expected_head=None)
    s.commit("policy", "a", "y", reason="r", author="a", expected_head=v1)
    with pytest.raises(VersioningError):
        s.commit("policy", "a", "z", reason="r", author="a", expected_head=v1)   # lost update
    other = s.commit("policy", "b", "q", reason="r", author="a", expected_head=None)
    with pytest.raises(VersioningError):
        s.rollback("policy", "a", other, reason="r", author="a")
    with pytest.raises(VersioningError):
        s.commit("policy", "a", "z", reason=" ", author="a", expected_head=s.head("policy", "a"))


# --- 4.6 state fabric + 4.15 knowledge graph -------------------------------------

def _fabric(tmp_path):
    ledger_path = str(tmp_path / "l.jsonl")
    ledger = EvidenceLedger("h", path=ledger_path)
    ledger.append("event", {"implementation": "impl.gen"})
    ledger.close()
    router = CapabilityRouter()
    router.register(Implementation("impl.canon", "cap.edges", lambda: 1, origin="CANONICAL"))
    router.register(Implementation("impl.gen", "cap.edges", lambda: 2, lifecycle="CANARY",
                                   origin="GENERATED", cost=2.0))
    router.select("cap.edges")
    store = ObjectStore(str(tmp_path / "objects"))
    v1 = store.commit("contract", "runtime", "a", reason="freeze", author="k", expected_head=None)
    store.commit("contract", "runtime", "b", reason="amend", author="alfonso_lopez",
                 expected_head=v1)
    f = StateFabric(str(tmp_path / "fabric.sqlite"))
    f.add_ledger("closure_ledger", ledger_path)
    f.add_manifests("organ_manifests", ORGANS)
    f.add_router("router", router)
    f.add_object_store("objects", store, [("contract", "runtime")])
    return f, ledger_path, router


def test_fabric_materializes_every_source_and_detects_drift(tmp_path):
    f, ledger_path, _ = _fabric(tmp_path)
    report = f.rebuild()
    assert all(r["rows"] > 0 and not r["problems"] for r in report.values()), report
    assert f.query("SELECT count(*) FROM organs")[0][0] == 3
    assert f.reconcile() == {}                                       # nothing moved
    lines = open(ledger_path).read().splitlines()
    open(ledger_path, "w").write(lines[0] + "\n" + lines[1].replace('"impl.gen"', '"forged"') + "\n")
    drift = f.reconcile()
    assert drift["closure_ledger"]["status"] == "integrity_failure"  # tamper is named, not absorbed
    with pytest.raises(PermissionError):
        f.query("DELETE FROM organs")


def test_graph_answers_provenanced_paths(tmp_path):
    f, _, _ = _fabric(tmp_path)
    f.rebuild()
    g = KnowledgeGraph(f)
    stats = g.project()
    assert stats["nodes"] > 10 and stats["edges"] > 10
    path = g.path("Organ:spiffe://uniimente.internal/organ/daleobanks",
                  "Organ:spiffe://uniimente.internal/organ/wealthmachine")
    assert path and path[0][0].startswith("Organ:") and all(hop[3] for hop in path)
    assert any(r == "consumed_by" for _, r, _, _ in path)
    assert g.path("LedgerRecord:closure_ledger:1", "Implementation:impl.gen")
    assert g.path("Version:" + f.query("SELECT sha FROM versions WHERE reason='amend'")[0][0],
                  "Object:contract/runtime")
    assert g.path("Implementation:impl.gen", "Organ:spiffe://uniimente.internal/organ/kernel") is None


# --- 4.10 discovery -------------------------------------------------------------

def test_discovery_finds_without_granting(tmp_path):
    _, _, router = _fabric(tmp_path)
    reg = GenomeRegistry()
    reg.register(CapabilityGenome(
        name="cap.edges", version="1", description="d", interface={"inputs": {"organs": "list"}, "outputs": {"edges": "list"}},
        contracts=[], authority=AuthorityEnvelope("internal_write", 0.0), acceptance_tests=["t"],
        failure_modes=["f"], recovery_path="rollback"))
    d = CapabilityDiscovery()
    assert d.index_manifests(ORGANS) > 0 and d.index_router(router) == 2 and d.index_genomes(reg) == 1
    pc = d.producers_and_consumers("wire-opportunity-packet")
    assert pc["producers"] and pc["consumers"] and pc["grants_access"] is False
    found = d.find("cap.edges")
    assert {l.kind for l in found} == {"implementation", "genome"}
    assert all(l.grants_access is False for l in d.find())
    genome = next(l for l in found if l.kind == "genome")
    assert genome.required_authority["max_consequence_class"] == "internal_write"
    router.set_lifecycle("cap.edges", "impl.gen", "QUARANTINED")
    d2 = CapabilityDiscovery(); d2.index_router(router)
    assert [l.provider for l in d2.find("cap.edges", selectable_only=True)] == ["impl.canon"]
