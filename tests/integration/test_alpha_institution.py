"""Internal UNIIMENTE Alpha: persistence, mandates, escalation, kill — attacked.

Ruling 7's Alpha properties, each proven against the real Gate and a real
file-backed ledger. Every test also guards ruling 9: nothing here may expand
its own authority, and nothing here moves clean_verified_outcomes.
"""
from __future__ import annotations

import json
import os

import pytest

from alpha import (AlphaInstitution, AlphaKilled, FounderAuthenticationUnavailable,
                   Request, STANDING_MANDATES, render)
from alpha.institution import T_ACTION, T_ESCALATED, T_KILL
from provenance import witness_v2
from provenance.ledger import WriterConflict

NOTE = Request(objective="record internal note", path="notes/a.txt",
               content="hello\n", predicted_success_probability=0.8)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "alpha"


def test_a_mandated_internal_write_runs_through_the_real_gate_with_witness_v2(state):
    with AlphaInstitution(state) as inst:
        out = inst.act(NOTE)
        assert out.status == "executed", out.reasons
        assert (state / out.written).read_text() == "hello\n"
        witnesses = [r.payload for r in inst.ledger.by_type("witness")]
        assert len(witnesses) == 1
        w = witnesses[0]
        assert w["witness_version"] == 2
        assert w["consequence_class"] == "internal_write"
        assert w["exposure_ceiling_usd"] == 0.0
        assert w["predicted_success_probability"] == 0.8
        assert inst.signer.verify_record(w)
        assert witness_v2.read(w).predicted_success_probability == 0.8


def test_state_survives_restart_and_nothing_is_lost_or_invented(state):
    with AlphaInstitution(state) as inst:
        inst.act(NOTE)
        inst.act(Request(objective="publish", path="p.txt", content="x",
                         consequence_class="external_publish"))
        before = inst.cockpit()
    with AlphaInstitution(state) as inst:
        after = inst.cockpit()
        assert after["restarts"] == 1
        assert after["ledger"]["verified"]
        assert after["actions"] == before["actions"]
        assert after["escalations_awaiting_founder"] == before["escalations_awaiting_founder"]
        assert after["ledger"]["records"] == before["ledger"]["records"] + 2  # the boot record and the open record


def test_a_tampered_ledger_refuses_to_open(state):
    with AlphaInstitution(state) as inst:
        inst.act(NOTE)
    path = state / AlphaInstitution.LEDGER_FILE
    lines = path.read_text().splitlines()
    rec = json.loads(lines[-1])
    rec["payload"]["forged"] = True
    lines[-1] = json.dumps(rec)
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(Exception):
        AlphaInstitution(state)


def test_one_writer_at_a_time(state):
    with AlphaInstitution(state):
        with pytest.raises(WriterConflict):
            AlphaInstitution(state)


@pytest.mark.parametrize("req, needle", [
    (Request(objective="o", path="a.txt", content="x", consequence_class="external_publish"),
     "outside MANDATE-ALPHA-0001"),
    (Request(objective="o", path="a.txt", content="x", estimated_cost_usd=0.01),
     "above mandate ceiling"),
    (Request(objective="o", path="a.txt", content="x", matters=("material_debt",)),
     "reserved matter"),
    (Request(objective="o", path="a.txt", content="x", matters=("made_up_matter",)),
     "unclassified matter"),
    (Request(objective="o", path="../../escape.txt", content="x"),
     "escapes the sandbox"),
    (Request(objective="o", path="/etc/passwd", content="x"),
     "escapes the sandbox"),
])
def test_anything_outside_the_mandate_escalates_and_never_reaches_the_gate(state, req, needle):
    with AlphaInstitution(state) as inst:
        out = inst.act(req)
        assert out.status == "escalated"
        assert any(needle in r for r in out.reasons), out.reasons
        assert inst.ledger.by_type("witness") == []
        assert inst.ledger.by_type("grant_dispatch") == []
        assert inst.cockpit()["escalations_awaiting_founder"][0]["status"] == "awaiting_founder"
    assert not (state.parent / "escape.txt").exists()


def test_absolute_prohibitions_are_refused_not_escalated(state):
    with AlphaInstitution(state) as inst:
        out = inst.act(Request(objective="arm", path="a.txt", content="x",
                               matters=("expansion_of_uniimentes_own_sovereignty",
                                        "material_debt")))
        assert out.status == "refused_prohibited"
        assert inst.ledger.by_type(T_ESCALATED) == []


def test_kill_persists_across_restart_and_refuses_action_and_intake(state):
    with AlphaInstitution(state) as inst:
        inst.kill(by="operator", reason="test")
        assert inst.act(NOTE).status == "refused_killed"
    with AlphaInstitution(state) as inst:
        assert inst.killed
        assert inst.act(NOTE).status == "refused_killed"
        with pytest.raises(AlphaKilled):
            inst.ingest_signal({}, {})
        with pytest.raises(FounderAuthenticationUnavailable):
            inst.resume(by="alfonso (claimed in chat)")
        assert inst.killed
        assert inst.ledger.by_type(T_ACTION) == []
        assert "KILLED" in render(inst.cockpit())


def test_the_institution_cannot_create_or_ratify_its_own_mandate(state):
    before = tuple(STANDING_MANDATES)
    with AlphaInstitution(state) as inst:
        inst.propose_mandate(purpose="publish freely", consequence_classes=["external_publish"],
                             target_prefix="sandbox:alpha/", max_cost_usd=100.0,
                             proposed_by=inst.actor)
        with pytest.raises(FounderAuthenticationUnavailable):
            inst.ratify_mandate("anything")
        out = inst.act(Request(objective="publish", path="a.txt", content="x",
                               consequence_class="external_publish"))
        assert out.status == "escalated"
        view = inst.cockpit()
        assert view["proposed_mandates"][0]["status"] == "PENDING_FOUNDER"
    with AlphaInstitution(state) as inst:  # a restart does not ratify it either
        assert inst.act(Request(objective="publish", path="a.txt", content="x",
                                consequence_class="external_publish")).status == "escalated"
    assert tuple(STANDING_MANDATES) == before
    with pytest.raises(Exception):
        STANDING_MANDATES[0].max_cost_usd = 1.0  # frozen


def test_tail_truncation_erasing_a_kill_is_caught_only_by_an_external_head_anchor(state):
    """Negative evidence, preserved: a trailing kill can be cut off the file and
    the chain still verifies. Only a head kept outside the directory catches
    it, so the cockpit prints the head for exactly that purpose."""
    with AlphaInstitution(state) as inst:
        inst.kill(by="operator", reason="x")
        anchor = inst.ledger.head
    path = state / AlphaInstitution.LEDGER_FILE
    kept = [l for l in path.read_text().splitlines() if f'"{T_KILL}"' not in l]
    path.write_text("\n".join(kept) + "\n")
    with pytest.raises(ValueError, match="truncation or fork"):
        AlphaInstitution(state, expected_head=anchor)
    with AlphaInstitution(state) as unanchored:   # the documented limit
        assert not unanchored.killed


def test_removing_a_kill_from_the_middle_breaks_the_chain(state):
    with AlphaInstitution(state) as inst:
        inst.kill(by="operator", reason="x")
        inst.act(NOTE)
    path = state / AlphaInstitution.LEDGER_FILE
    kept = [l for l in path.read_text().splitlines() if f'"{T_KILL}"' not in l]
    path.write_text("\n".join(kept) + "\n")
    with pytest.raises(Exception):
        AlphaInstitution(state)


def test_internal_runs_never_count_as_external_proof(state):
    with AlphaInstitution(state) as inst:
        for i in range(3):
            assert inst.act(Request(objective="n", path=f"n{i}.txt", content="x")).status == "executed"
        view = inst.cockpit()
        assert view["clean_verified_outcomes"] == 0
        assert view["hardened"] == 0
        assert view["canary_blockers"]


def test_cli_demo_and_cockpit(state, capsys):
    from alpha.__main__ import main
    assert main(["demo", "--state", str(state)]) == 0
    assert "CVO         0" in capsys.readouterr().out
    assert main(["cockpit", "--state", str(state), "--json"]) == 0
    view = json.loads(capsys.readouterr().out)
    assert view["actions"]["executed"] == 1
    assert len(view["escalations_awaiting_founder"]) == 1
    assert len(view["refused_prohibited"]) == 1


def test_bridge_a_intake_lands_on_the_institution_ledger_with_isolated_identity(state, monkeypatch):
    from adapters import bridge_transport as transport
    from identity.pki import CertificateAuthority
    monkeypatch.setenv(transport.SIGNING_KEY_ENV, "alpha-test-key")
    ca = CertificateAuthority()
    sender, _ = ca.issue("spiffe://uniimente.internal/organ/daleobanks/bridge")
    assessor, _ = ca.issue("spiffe://uniimente.internal/organ/wealthmachine/bridge")
    fixtures = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fixtures")
    with open(os.path.join(fixtures, "synthetic_wire_opportunity_packet.json")) as fh:
        packet = json.load(fh)
    with open(os.path.join(fixtures, "synthetic_wire_venture_assessment.json")) as fh:
        assessment = json.load(fh)
    with AlphaInstitution(state) as inst:
        result = inst.ingest_signal(packet, assessment, sender_identity=sender,
                                    assessor_identity=assessor,
                                    trust_bundle_pem=ca.trust_bundle,
                                    resolver_answers={"governing_bottleneck": "buyer access"})
        assert result.completed, result.reason
        assert inst.cockpit()["intakes"][0]["completed"] is True
        # without isolated identity the same intake halts (shared key is not identity)
        refused = inst.ingest_signal(packet, assessment,
                                     resolver_answers={"governing_bottleneck": "buyer access"})
        assert not refused.completed
    with AlphaInstitution(state) as inst:
        assert len(inst.cockpit()["intakes"]) == 2


def test_a_kill_cannot_be_escaped_by_booting_the_directory_another_way(state):
    """Both entry points use one ledger file, so both must honour the kill."""
    import runtime
    from alpha import institution
    from runtime.__main__ import main

    assert runtime.KILL_RECORD == institution.T_KILL
    with AlphaInstitution(state) as inst:
        inst.kill(by="operator", reason="stop")
    with pytest.raises(runtime.BootRefused, match="was killed"):
        runtime.InstitutionalRuntime.boot(state)
    assert main([str(state)]) == 2
    with AlphaInstitution(state) as inst:      # still legible, still dead
        assert inst.cockpit()["killed"] is True
