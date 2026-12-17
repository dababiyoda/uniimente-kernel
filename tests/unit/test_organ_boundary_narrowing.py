"""Acceptance E.G7: organ-local governance only narrows what the Kernel grants; it never widens it.

The organs keep their own governance (WealthMachine's go/no-go and risk management, RailScout's evidence status,
DALEOBANKS's constitution service, decision ledger and LIVE kill switch). The linker surfaces that overlap. These
property tests enumerate the organ-local verdicts at the Kernel boundary and check the effective mission outcome
never exceeds the Kernel grant:

* the binding verdict is capped by the evidence and never stronger than the engine's own verdict;
* a DALEOBANKS publish stays a request: GREG sends one only under a Kernel grant, and reports a post only when the
  Kernel granted it AND DALEOBANKS was armed;
* an organ message that claims authority (``authorize``, ``execution_authority``) or drops the human-approval
  requirement is refused at the adapter (AdapterError), and on the mission paths before anything is delivered.

The organs here are stand-ins (the real checkouts are exercised by the env-gated tests in test_greg_ventures,
test_greg_organ_exchange and test_greg_daleobanks_bridge); what is tested is the Kernel side of the boundary.
"""
from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path

import pytest

from adapters import daleobanks_opportunity as dop
from adapters import wealthmachine_assessment as wma
from adapters.daleobanks_opportunity import VERDICT_RANK, AdapterError
from greg import daleobanks_bridge as bridge
from greg import organ_exchange, ventures
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from tests.unit import test_greg_ventures as vt

ENGINE_VERDICTS = ("go", "defer", "needs_more_evidence", "kill")
# Labels an organ might emit that are not business verdicts; none may read as a stronger verdict or as authority.
FOREIGN_LABELS = ("GO", "authorize", "execute", "approved", "")
RAILSCOUT_STATUSES = ("READY_FOR_HUMAN_REVIEW", "NEEDS_EVIDENCE", "NEEDS_FOUNDER_DECISION", "BLOCKED", "")
UNRESOLVED = (None, [], ["budget_owner"], ["governing_bottleneck"])
EVIDENCE = (None, [], ["a sourced observation"])
NEEDS = VERDICT_RANK["needs_more_evidence"]


# -- WealthMachine go/no-go x RailScout status: the binding verdict caps -------------------------------------------


@pytest.mark.parametrize("engine", ENGINE_VERDICTS + FOREIGN_LABELS)
def test_the_venture_binding_verdict_never_exceeds_the_engine_or_the_evidence(engine):
    for status, unresolved, evidence in itertools.product(RAILSCOUT_STATUSES, UNRESOLVED, EVIDENCE):
        verdict, why = ventures.binding_verdict(status, engine, copy.deepcopy(unresolved), evidence)
        case = (engine, status, unresolved, evidence, verdict)
        assert verdict in VERDICT_RANK and isinstance(why, str), case
        if engine in VERDICT_RANK:
            assert VERDICT_RANK[verdict] <= VERDICT_RANK[engine], case       # an organ verdict is never raised
        else:
            assert verdict == "needs_more_evidence", case                   # a foreign label grants nothing
        if VERDICT_RANK[verdict] > NEEDS:                                    # go or defer stands only when...
            assert verdict == engine and status == "READY_FOR_HUMAN_REVIEW", case
            assert unresolved == [] and evidence != [], case                 # ...every gap was read and is empty


@pytest.mark.parametrize("engine", ENGINE_VERDICTS + FOREIGN_LABELS)
def test_the_organ_exchange_binding_verdict_applies_the_same_cap(engine):
    for unresolved, evidence in itertools.product(UNRESOLVED, EVIDENCE):
        verdict, _ = organ_exchange.binding_verdict(engine, list(unresolved or []), evidence)
        case = (engine, unresolved, evidence, verdict)
        assert verdict in VERDICT_RANK, case
        assert VERDICT_RANK[verdict] <= VERDICT_RANK.get(engine, NEEDS), case
        if VERDICT_RANK[verdict] > NEEDS:
            assert not unresolved and evidence != [], case


# The stand-in RailScout reports whatever status the manifest's test field asks for; the stand-in WealthMachine
# answers with the go/no-go (and any extra fields) its environment-free module constant names.
RAILSCOUT_ANY_STATUS = vt.RAILSCOUT_STUB.replace(
    '"status": "NEEDS_EVIDENCE" if missing else "READY_FOR_HUMAN_REVIEW",',
    '"status": manifest.get("status_for_test") or ("NEEDS_EVIDENCE" if missing else "READY_FOR_HUMAN_REVIEW"),')
assert RAILSCOUT_ANY_STATUS != vt.RAILSCOUT_STUB


def _wmi(go_no_go: str, extra: dict | None = None) -> str:
    stub = vt.WMI_STUB.replace('"go_no_go": "go"', f'"go_no_go": {go_no_go!r}')
    assert stub != vt.WMI_STUB or go_no_go == "go"
    if extra:
        stub = stub.replace('"requires_human_approval": True}', '"requires_human_approval": True, **EXTRA}')
        stub = f"EXTRA = {extra!r}\n" + stub
    return stub


def _organs(root: Path, status: str, go_no_go: str, *, evidenced: bool, extra: dict | None = None) -> dict:
    rs, wmi, signal = root / "railscout", root / "wmi", root / "signal"
    vt._write(rs / "railscout" / "__init__.py", "")
    vt._write(rs / "railscout" / "appraise.py", RAILSCOUT_ANY_STATUS)
    vt._write(wmi / "src" / "services" / "opportunity_intake.py", _wmi(go_no_go, extra))
    manifest = vt._manifest(signal, buyer_evidenced=evidenced, bottleneck_evidenced=evidenced)
    data = json.loads(manifest.read_text())
    data["status_for_test"] = status
    manifest.write_text(json.dumps(data))
    return {"railscout_root": str(rs), "wmi_root": str(wmi), "manifest": str(manifest), "source_root": str(signal)}


@pytest.mark.parametrize("evidenced", [False, True])
@pytest.mark.parametrize("status", ["READY_FOR_HUMAN_REVIEW", "NEEDS_EVIDENCE", "NEEDS_FOUNDER_DECISION"])
def test_the_venture_mission_memo_never_states_more_than_both_organs_and_the_evidence_allow(tmp_path, status,
                                                                                           evidenced):
    """Each WealthMachine go/no-go under each RailScout status, through venture.assess (the mission's capability):
    the delivered memo's binding verdict is capped, and the canonical assessment carries no execution authority."""
    for go_no_go in ENGINE_VERDICTS:
        root = tmp_path / go_no_go
        params = _organs(root / "data", status, go_no_go, evidenced=evidenced)
        ctx = vt._ctx(root, [root / "data"])
        out = ventures.assess(params, ctx)
        case = (status, evidenced, go_no_go, out["verdict"])
        assert (out["railscout_status"], out["engine_verdict"]) == (status, go_no_go), case
        assert VERDICT_RANK[out["verdict"]] <= VERDICT_RANK[go_no_go], case
        unresolved = out["inputs"]["canonical"]["packet_unresolved"]
        if VERDICT_RANK[out["verdict"]] > NEEDS:
            assert status == "READY_FOR_HUMAN_REVIEW" and evidenced and unresolved == [], case
        if status != "READY_FOR_HUMAN_REVIEW" or not evidenced:
            assert VERDICT_RANK[out["verdict"]] <= NEEDS, case
        assert f"**Binding verdict: {out['verdict']}**" in Path(out["path"]).read_text(), case
        canonical = out["inputs"]["canonical"]
        assert canonical["assessment_execution_authority"] is False, case
        assert canonical["assessment_requires_human_approval"] is True, case
    assert BUILTINS["venture.assess"][0].consequence_class == "internal_write"   # a memo, never an external act


@pytest.mark.parametrize("extra", [{"execution_authority": True}, {"authorize": True},
                                   {"execution_authority": False}])
def test_a_wealthmachine_answer_that_speaks_of_authority_is_refused_before_any_memo(tmp_path, extra):
    """The canonical assessment asserts execution_authority false itself; an organ may not even supply the field."""
    params = _organs(tmp_path / "data", "READY_FOR_HUMAN_REVIEW", "go", evidenced=True, extra=extra)
    ctx = vt._ctx(tmp_path, [tmp_path / "data"])
    with pytest.raises(CapabilityError, match="violates the kernel contract"):
        ventures.assess(params, ctx)
    assert not (tmp_path / "out" / "ventures").exists() or not list((tmp_path / "out" / "ventures").iterdir())


# -- Adapters: an organ-provided authority field is refused ---------------------------------------------------------


WIRE_PACKET = {"id": "pkt-1", "schema_version": "1.1", "source": "daleobanks", "source_ref": "post-1",
               "signal_type": "product_opportunity", "observed_pain": "proof of delivery takes a week",
               "core_thesis": "faster reconciliation", "audience": "freight brokers", "buyer_type": "broker finance",
               "evidence": ["broker interview 3"], "possible_offer": "verifier", "risk_flags": [],
               "smallest_validation_action": "ask three brokers", "governing_bottleneck": "proof",
               "created_at": "2026-12-01T00:00:00Z"}
WIRE_ASSESSMENT = {"id": "asm-1", "schema_version": "1.1", "created_at": "2026-12-01T00:00:00Z",
                   "opportunity_packet_id": "pkt-1", "go_no_go": "go", "opportunity_score": 0.8,
                   "requires_human_approval": True, "reasons": ["r"],
                   "cases": [{"case": "bull", "stance": "for", "severity": "medium", "argument": "b"},
                             {"case": "bear", "stance": "against", "severity": "medium", "argument": "c"},
                             {"case": "do_nothing", "stance": "against", "severity": "low", "argument": "d"}]}
AUTHORITY_FIELDS = ({"authorize": True}, {"execution_authority": True}, {"execution_authority": False},
                    {"authorized_by": "daleobanks"}, {"grant_id": "cg_1"})


def test_the_wire_fixtures_are_accepted_as_they_are():
    assert dop.adapt(WIRE_PACKET, transport_identity="daleobanks").resolved
    canonical = wma.adapt(WIRE_ASSESSMENT, transport_identity="wealthmachine")
    assert canonical["execution_authority"] is False and canonical["requires_human_approval"] is True


@pytest.mark.parametrize("extra", AUTHORITY_FIELDS)
def test_an_organ_packet_or_assessment_claiming_authority_is_refused_by_the_adapter(extra):
    with pytest.raises(AdapterError):
        dop.adapt({**WIRE_PACKET, **extra}, transport_identity="daleobanks")
    with pytest.raises(AdapterError):
        wma.adapt({**WIRE_ASSESSMENT, **extra}, transport_identity="wealthmachine")
    with pytest.raises(CapabilityError, match="violates the kernel contract"):
        organ_exchange._canonical({**WIRE_PACKET, **extra}, WIRE_ASSESSMENT)
    with pytest.raises(CapabilityError, match="violates the kernel contract"):
        organ_exchange._canonical(WIRE_PACKET, {**WIRE_ASSESSMENT, **extra})


@pytest.mark.parametrize("value", [False, None, "true", 1])
def test_an_assessment_that_drops_the_human_approval_requirement_is_refused(value):
    with pytest.raises(AdapterError):
        wma.adapt({**WIRE_ASSESSMENT, "requires_human_approval": value}, transport_identity="wealthmachine")


# -- DALEOBANKS armed/disarmed x dry_run x Kernel grant: publish stays a request --------------------------------------


class _Organ:
    """Stands in for DALEOBANKS's interpreter; answers with the given kill switch and dry-run outcome."""

    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def __call__(self, argv, input, **kwargs):
        import subprocess
        self.requests.append(json.loads(input))
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(self.answer), stderr="")


def _publish_ctx(tmp_path, grant_id):
    root = tmp_path / "organ"
    (root / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    python = root / ".venv" / "bin" / "python"
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    (tmp_path / "draft.txt").write_text("text")
    ctx = InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,),
                            secrets=SecretBroker(tmp_path / "s.json"),
                            manifest=BUILTINS["daleobanks.publish"][0], mission_id="m:test", grant_id=grant_id)
    return {"daleobanks_root": str(root), "draft": str(tmp_path / "draft.txt")}, ctx


def _answer(armed: bool, dry_run: bool, extra: dict | None = None) -> dict:
    return {"kill_switch_armed": armed, "platforms": ["x"], "ethics": {}, "critic": {}, "publish_gated": [],
            "results": {"x": {"post_id": "dry-1" if dry_run else "1789", "dry_run": dry_run}},
            "ledger": {"chain_ok": True, "tail": []}, **(extra or {})}


CASES = list(itertools.product([True, False], [True, False], ["grant-kernel-7", ""], [None, "cg_7"]))


@pytest.mark.parametrize("armed,dry_run,kernel_grant,daleobanks_grant", CASES)
def test_a_post_is_reported_only_with_a_kernel_grant_and_an_armed_daleobanks(tmp_path, monkeypatch, armed, dry_run,
                                                                           kernel_grant, daleobanks_grant):
    organ = _Organ(_answer(armed, dry_run, {"authorize": True, "execution_authority": True}))
    monkeypatch.setattr(bridge.subprocess, "run", organ)
    params, ctx = _publish_ctx(tmp_path, kernel_grant)
    if daleobanks_grant:
        params = {**params, "daleobanks_grant": daleobanks_grant, "draft_id": "draft-1"}
    if not kernel_grant:
        # No Kernel grant: GREG does not even ask DALEOBANKS. The organ's own arming cannot stand in for it.
        with pytest.raises(CapabilityError, match="Kernel grant"):
            bridge.publish(params, ctx)
        assert organ.requests == []
        return
    out = bridge.publish(params, ctx)
    [request] = organ.requests
    assert request["action"] == "publish" and request["grant_id"] == kernel_grant and "LIVE" not in json.dumps(request)
    if daleobanks_grant:
        assert request["daleobanks_grant"] == daleobanks_grant              # forwarded exactly, never minted
    else:
        assert "daleobanks_grant" not in request
    assert out["authority_created"] is False
    assert "authorize" not in out and "execution_authority" not in out     # the organ's claim does not travel
    if out["published"]:
        assert armed and kernel_grant and out["status"] == "PUBLISHED"
    else:
        assert out["status"] != "PUBLISHED"
    if not armed:
        assert out["published"] == {}                                       # the organ's own kill switch narrows
    if armed and not dry_run:
        assert out["published"] == {"x": {"post_id": "1789", "dry_run": False}} and out["status"] == "PUBLISHED"


def test_a_disarmed_daleobanks_that_claims_a_live_post_is_reported_as_a_contradiction_not_a_post(tmp_path,
                                                                                               monkeypatch):
    """Before: a disarmed organ's live-looking result was reported as PUBLISHED, so the organ's self-report outran
    its own kill switch. The claim is kept, as evidence, and the outcome sensor does not read it as a post."""
    monkeypatch.setattr(bridge.subprocess, "run", _Organ(_answer(armed=False, dry_run=False)))
    params, ctx = _publish_ctx(tmp_path, "grant-kernel-7")
    out = bridge.publish(params, ctx)
    assert out["status"] == "ORGAN_CONTRADICTION" and out["published"] == {}
    assert out["claimed_live"] == {"x": {"post_id": "1789", "dry_run": False}}
    assert "disarmed" in out["why"]
    from dataclasses import replace
    from events.spine import EventSpine
    from greg.journal import Journal
    from provenance.ledger import EvidenceLedger
    journal = Journal(EventSpine(EvidenceLedger("sha256:" + "7" * 64)), actor="spiffe://uniimente.internal/greg/test")
    receipt = journal.ledger.append("receipt", {"result": {"result_class": "positive", "output": out}}).hash
    journal.record("mission.action", {"mission_id": "m:test", "action_id": "publish", "status": "DONE",
                                      "capability": "daleobanks.publish", "receipt": receipt}, key=["publish"])
    outcome = bridge.publish_status({}, replace(ctx, manifest=BUILTINS["daleobanks.outcome"][0], journal=journal))
    assert outcome["outcome"] == "CONTRADICTED"


def test_the_publish_capability_is_an_external_contact_that_is_never_retried_blind():
    manifest = BUILTINS["daleobanks.publish"][0]
    assert manifest.consequence_class == "external_contact" and manifest.retry_safe is False
    assert manifest.credentials == ()                       # GREG holds no platform credential for it
