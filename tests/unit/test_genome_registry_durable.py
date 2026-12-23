"""Genome lifecycle, resolution and restart (FBO §4.3)."""
import pytest

from capabilities.genome import AuthorityEnvelope, CapabilityGenome, GenomeError, GenomeRegistry
from provenance.ledger import EvidenceLedger

ALFONSO = "Alfonso Lopez"


def genome(name="a", version="1.0", **kw):
    base = dict(name=name, version=version, description="d",
                interface={"inputs": {"x": "str"}, "outputs": {"y": "str"}},
                contracts=[], authority=AuthorityEnvelope("internal_write", 1.0),
                acceptance_tests=["t"], failure_modes=["f"], recovery_path="r")
    base.update(kw)
    return CapabilityGenome(**base)


@pytest.fixture
def ledger():
    return EvidenceLedger("sha256:" + "a" * 64)


def test_a_registry_survives_a_restart(ledger):
    reg = GenomeRegistry(ledger)
    reg.register(genome(requires={"b": ">=1"}))
    reg.set_lifecycle("a", "1.0", "ACTIVE", operator="op", authorized_by=ALFONSO)
    reg.record_benchmark("a", "1.0", metric="ms", value=3.0, evidence_ref="sha256:x")
    again = GenomeRegistry.resume(ledger)
    assert again.get("a", "1.0") == reg.get("a", "1.0")
    assert again.lifecycle("a", "1.0") == "ACTIVE"
    assert again.benchmarks("a", "1.0") == reg.benchmarks("a", "1.0")


def test_quarantine_holds_across_restart_and_re_registration(ledger):
    reg = GenomeRegistry(ledger)
    reg.register(genome())
    reg.set_lifecycle("a", "1.0", "QUARANTINED", operator="op")
    again = GenomeRegistry.resume(ledger)
    again.register(genome())
    ok, why = again.may_instantiate("a", "1.0", requested_class="read_only",
                                    requested_budget_usd=0)
    assert not ok and "quarantined" in why
    with pytest.raises(GenomeError, match="named human"):
        again.set_lifecycle("a", "1.0", "TESTED", operator="op")


def test_the_same_version_cannot_be_re_registered_wider():
    reg = GenomeRegistry()
    reg.register(genome())
    with pytest.raises(GenomeError, match="new version"):
        reg.register(genome(authority=AuthorityEnvelope("external_contact", 1000.0)))


def test_editing_the_callers_object_does_not_widen_the_registered_one():
    reg = GenomeRegistry()
    g = genome()
    reg.register(g)
    g.authority.budget_ceiling_usd = 1e6
    assert reg.get("a", "1.0").authority.budget_ceiling_usd == 1.0


@pytest.mark.parametrize("who", [None, "", "UNIIMENTE", "a", "a@1.0"])
def test_only_a_named_human_puts_a_genome_into_service(who):
    reg = GenomeRegistry()
    reg.register(genome())
    with pytest.raises(GenomeError):
        reg.set_lifecycle("a", "1.0", "ACTIVE", operator="op", authorized_by=who)


def test_resolution_backtracks_and_orders_dependencies_first():
    reg = GenomeRegistry()
    reg.register(genome("app", requires={"lib": ">=1", "base": "<2"}))
    reg.register(genome("lib", "2.0", requires={"base": ">=2"}))   # newest, and a dead end
    reg.register(genome("lib", "1.10", requires={"base": ">=1"}))
    reg.register(genome("lib", "1.9"))
    reg.register(genome("base", "1.5"))
    reg.register(genome("base", "2.0"))
    got = [(g.name, g.version) for g in reg.resolve("app")]
    assert got == [("base", "1.5"), ("lib", "1.10"), ("app", "1.0")]


def test_incompatible_quarantined_and_missing_are_refused():
    reg = GenomeRegistry()
    reg.register(genome("app", requires={"lib": ">=1"}))
    with pytest.raises(GenomeError, match="no compatible"):
        reg.resolve("app")
    reg.register(genome("lib", incompatible_with={"app": "<2"}))
    with pytest.raises(GenomeError, match="no compatible"):
        reg.resolve("app")
    reg.register(genome("lib", "1.1"))
    assert [g.version for g in reg.resolve("app")] == ["1.1", "1.0"]
    reg.set_lifecycle("lib", "1.1", "QUARANTINED", operator="op")
    with pytest.raises(GenomeError, match="no compatible"):
        reg.resolve("app")


def test_a_cycle_is_an_error_not_a_hang():
    reg = GenomeRegistry()
    reg.register(genome("a", requires={"b": ""}))
    reg.register(genome("b", requires={"a": ""}))
    with pytest.raises(GenomeError, match="cycle"):
        reg.resolve("a")


@pytest.mark.parametrize("bad", [{"requires": {"b": "newest"}}, {"requires": {"a": ">=1"}},
                                 {"procedures": {"escalate": "x"}}])
def test_malformed_declarations_do_not_register(bad):
    with pytest.raises(GenomeError):
        GenomeRegistry().register(genome(**bad))
