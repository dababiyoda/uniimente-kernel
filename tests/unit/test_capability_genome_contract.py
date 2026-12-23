"""Gap #12: the capability genome is typed at its boundary — and the type agrees
with the code that already validates it.

A schema and a validate() method that disagree are two contracts wearing one
name: a genome built in-process and one arriving over the wire would be held to
different standards, and nothing would notice. So the decisive test here is
parity — for every case, `CapabilityGenome.validate()` accepts iff the schema
accepts — over real genomes and over one adversarial mutation per rule.
"""
from __future__ import annotations

import copy
import json
import os
from dataclasses import asdict

import jsonschema
import pytest

from capabilities.genome import (CONSEQUENCE_CLASSES, KNOWN_CONTRACTS,
                                 AuthorityEnvelope, CapabilityGenome)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHEMA = json.load(open(os.path.join(ROOT, "contracts", "capability-genome.schema.json")))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)


def _base() -> dict:
    return asdict(CapabilityGenome(
        name="proof.audit", version="1.0.0", description="accepted evidence",
        interface={"inputs": {"request": "dict"}, "outputs": {"packet": "dict"}},
        contracts=["event", "outcome"],
        authority=AuthorityEnvelope("internal_write", 10.0),
        acceptance_tests=["test_x"], failure_modes=["timeout"],
        recovery_path="discard and re-run"))


def _code_accepts(d: dict) -> bool:
    try:
        g = CapabilityGenome(**{**d, "authority": AuthorityEnvelope(**d["authority"])})
        return g.validate() == []
    except TypeError:          # missing/extra constructor field
        return False


def _schema_accepts(d: dict) -> bool:
    return VALIDATOR.is_valid(d)


def _mutate(path: tuple, value):
    d = _base()
    target = d
    for k in path[:-1]:
        target = target[k]
    target[path[-1]] = value
    return d


MUTATIONS = {
    "empty name":                  _mutate(("name",), ""),
    "empty version":               _mutate(("version",), ""),
    "empty description":           _mutate(("description",), ""),
    "empty recovery path":         _mutate(("recovery_path",), ""),
    "UNIIMENTE as legal operator": _mutate(("legal_operator",), "UNIIMENTE"),
    "no inputs":                   _mutate(("interface", "inputs"), {}),
    "no outputs":                  _mutate(("interface", "outputs"), {}),
    "unknown contract":            _mutate(("contracts",), ["event", "made-up"]),
    "no acceptance tests":         _mutate(("acceptance_tests",), []),
    "no failure modes":            _mutate(("failure_modes",), []),
    "unknown consequence class":   _mutate(("authority", "max_consequence_class"), "cosmic"),
    "negative budget":             _mutate(("authority", "budget_ceiling_usd"), -1),
    "financial without a human":   _mutate(("authority", "max_consequence_class"), "financial"),
    "irreversible without a human": _mutate(("authority", "max_consequence_class"), "irreversible"),
}


def test_the_base_genome_is_accepted_by_both():
    assert _code_accepts(_base()) and _schema_accepts(_base())


@pytest.mark.parametrize("label", sorted(MUTATIONS))
def test_every_rule_is_enforced_identically_by_code_and_schema(label):
    d = MUTATIONS[label]
    code, schema = _code_accepts(d), _schema_accepts(d)
    assert code == schema, f"{label}: validate() says {code}, schema says {schema}"
    assert code is False, f"{label} should be refused by both"


def test_financial_with_a_human_is_accepted_by_both():
    d = _mutate(("authority", "max_consequence_class"), "financial")
    d["authority"]["requires_human"] = True
    assert _code_accepts(d) and _schema_accepts(d)


def test_the_schema_vocabularies_are_the_codes_vocabularies():
    """Read from the code at test time, so a new contract or class added to the
    module without the schema fails here instead of drifting silently."""
    props = SCHEMA["properties"]
    assert props["contracts"]["items"]["enum"] == list(KNOWN_CONTRACTS)
    assert (props["authority"]["properties"]["max_consequence_class"]["enum"]
            == list(CONSEQUENCE_CLASSES))


def test_the_schema_covers_exactly_the_dataclass_fields():
    assert set(SCHEMA["properties"]) == set(_base())
    assert set(SCHEMA["required"]) == set(_base())
    assert SCHEMA["additionalProperties"] is False


def test_a_real_bridge_g_extraction_satisfies_the_contract():
    """Not a literal: the genome Bridge G extracts from an action Bridge C ran.

    Every other genome in this repository is written by hand inside a probe,
    so this is the one case where the schema meets a genome the institution
    produced. The first draft of this test fell back to pytest.skip when it
    could not find a helper — a silently skipped real-data case is the same
    shape as the vacuous seam checks fixed today, so it calls Bridge C itself.
    """
    from bridges import experiment_to_reality as bridge_c
    from bridges import workflow_to_capability as bridge_g
    from compiler.ucl_compiler import compile_constitution
    from identity.machine_passport import PassportRegistry
    from policy.consequence_gate import ConsequenceGate
    from provenance.commit_witness import WitnessSigner
    from provenance.ledger import EvidenceLedger
    from tests.integration.test_bridge_workflow_to_capability import MODES, spec

    compiled = compile_constitution(ROOT)
    passports = PassportRegistry()
    ledger = EvidenceLedger(compiled.constitution_hash)
    gate = ConsequenceGate(compiled=compiled, passports=passports, ledger=ledger,
                           signer=WitnessSigner(env="development"))
    actor = passports.issue(
        kind="agent", creator="alfonso", owner_organ="uniimente-kernel",
        legal_principal="alfonso_lopez", declared_capabilities=["experiment.run"],
        budget_ceiling_usd=5.0, consequence_class="internal_write")
    run = bridge_c.run(spec(), gate=gate, passports=passports,
                       actor=actor.passport_id, measure=lambda s: 2.0, ledger=ledger,
                       authorizer=lambda p: gate.grants.issue_single_action(
                           proposal=p, policy_version="1.0.0"))
    assert run.completed, run.reason

    result = bridge_g.extract(ledger, run.action_id, passports=passports,
                              failure_modes=MODES)
    assert result.completed, result.reason
    VALIDATOR.validate(asdict(result.genome))
