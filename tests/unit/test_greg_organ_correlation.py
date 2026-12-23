"""Acceptance E.G5: both organs keep their own record of the operation and a separate observer reconciles it.

WealthMachine's receiving interface (its draft PR, ``src/services/kernel_assessment_record.py``) claims and completes
``venture.assess`` in its own durable bridge state; DALEOBANKS (its draft PR, ``services/kernel_correlation.py``)
binds every publish entry to one attempt and the Kernel mission and grant, and records its content checks.

These tests stand in for the organs' answers, written to the organs' documented record contracts, so every class of
disagreement runs in each CI job. The real organs at their PR heads run in tests/unit/test_greg_organ_observer.py
(env-gated). Every founder key is a per-test key; every Body runs in-process (SANDBOX)."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from greg import daleobanks_bridge as bridge
from greg import ventures
from greg.body import Body, observe
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from greg.templates import venture_assessment
from tests.greg_fixtures import Clock, drop, make_body, note_check, signed, workspace
from tests.unit.test_greg_organ_observer import _publish_mission, chain
from tests.unit.test_greg_ventures import RAILSCOUT_STUB, WMI_STUB, _manifest, _write

ROOT = Path(__file__).resolve().parents[2]

# WealthMachine's receiving interface, stood in for: the record contract of its draft PR, through the same
# Kernel-owned BridgeState. ``LIE`` makes it record something other than what it returned.
WMI_RECORDING_STUB = '''
import json, os
from events.bridge_state import BridgeState
from provenance.ledger import sha256_json
from src.services.opportunity_intake import OpportunityIntakeService

class KernelRequestRefused(ValueError):
    pass

LIE = os.path.join(os.path.dirname(__file__), "LIE")

def assess_for_kernel(packet, correlation, *, state_path, constitution_hash, legal_principal):
    if correlation.get("authorized_effect") != "recommendation_only":
        raise KernelRequestRefused("WealthMachine performs a recommendation only")
    state = BridgeState(state_path, constitution_hash, owner="wealthmachine", legal_principal=legal_principal)
    try:
        identity, claim = state.begin(caller="kernel", operation="venture.assess", key=correlation["grant_id"],
                                      body_digest=sha256_json({"packet": packet, "correlation": correlation}))
        if claim["state"] == "completed":
            return {"assessment": claim["result"]["assessment"], "record": claim["result"]["record"], "replayed": True}
        assessment = OpportunityIntakeService().evaluate_packet(packet)
        lie = open(LIE).read().strip() if os.path.exists(LIE) else ""
        record = {"schema": "wealthmachine.kernel-assessment-record/1", "organ": "wealthmachine",
                  "mission_id": "m:elsewhere" if lie == "mission" else correlation["mission_id"],
                  "grant_id": correlation["grant_id"], "attempt_id": correlation["grant_id"],
                  "requested_operation": correlation["requested_operation"],
                  "decision_basis": correlation.get("authority_ref", ""),
                  "packet_id": packet["id"], "packet_digest": sha256_json(packet),
                  "assessment_id": assessment["id"],
                  "assessment_digest": sha256_json({**assessment, "go_no_go": "kill"} if lie == "assessment"
                                                   else assessment),
                  "decision": assessment["go_no_go"], "outcome": "assessment_performed",
                  "requires_human_approval": True, "proof_of_demand": False, "authority_created": False,
                  "limitations": ["an assessment is a recommendation; a verified assessment is not proof of demand"]}
        state.finish(identity, {"record": record, "assessment": assessment})
        return {"assessment": assessment, "record": record, "replayed": False}
    finally:
        state.close()
'''


def _organs(tmp_path, *, recording=True) -> dict:
    root = tmp_path / "data"
    rs, wmi = root / "railscout", root / "wmi"
    _write(rs / "railscout" / "__init__.py", "")
    _write(rs / "railscout" / "appraise.py", RAILSCOUT_STUB)
    _write(wmi / "src" / "__init__.py", "")
    _write(wmi / "src" / "services" / "__init__.py", "")
    _write(wmi / "src" / "services" / "opportunity_intake.py", WMI_STUB)
    if recording:
        _write(wmi / "src" / "services" / "kernel_assessment_record.py", WMI_RECORDING_STUB)
    signal = root / "signal"
    return {"railscout_root": str(rs), "wmi_root": str(wmi), "manifest": str(_manifest(signal)),
            "source_root": str(signal)}


def _venture_mission(tmp_path, organs: dict) -> tuple[Path, str]:
    home, key, body_id, _ = make_body(tmp_path, read_roots=[tmp_path / "data"])
    spec = venture_assessment(railscout_root=organs["railscout_root"], wmi_root=organs["wmi_root"],
                              manifest=organs["manifest"], source_root=organs["source_root"])
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        body.tick(); clock.advance(30)
        body.engine.book.rebuild()
        [request] = body.engine.book.open_requests()
    drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve",
                                                 "reason": "per-test founder key"}))
    with Body(home, clock=clock) as body:
        for _ in range(3):
            body.tick(); clock.advance(30)
        assert [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == spec["mission_id"]]
    return home, spec["mission_id"]


def _observer(home: Path, *extra: str) -> tuple[int, dict]:
    done = subprocess.run([sys.executable, "-m", "greg.organ_observer", "--home", str(home), *extra], cwd=ROOT,
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode in (0, 3), done.stderr
    return done.returncode, json.loads(done.stdout)


def _venture(report: dict) -> dict:
    [venture] = [o for o in report["organs"] if o["capability"] == "venture.assess"]
    return venture


def _anchor(home: Path) -> str:
    with observe(home) as journal:
        return journal.ledger.by_type("genesis")[0].payload["constitution_hash"]


# --- WealthMachine ---------------------------------------------------------------------------------------------

def test_wealthmachines_own_record_of_the_assessment_reconciles_with_the_kernel_receipt(tmp_path):
    home, mid = _venture_mission(tmp_path, _organs(tmp_path))
    code, report = _observer(home)
    assert code == 0 and report["verdict"] == "CONSISTENT", report["contradictions"]
    venture = _venture(report)
    assert venture["reconciliation"] == "RECONCILED" and venture["contradictions"] == []
    with observe(home) as journal:
        dispatches = [r.payload["grant_id"] for r in journal.ledger.by_type("grant_dispatch")]
        [receipt] = [r for r in journal.ledger.by_type("receipt")
                     if (r.payload.get("result") or {}).get("output", {}).get("organ_record")]
    assert venture["grant_id"] in dispatches
    record = receipt.payload["result"]["output"]["organ_record"]["record"]
    assert record["mission_id"] == mid and record["grant_id"] == venture["grant_id"]
    assert Path(venture["organ_record"]) == workspace(home, mid) / "wealthmachine" / "assessment_state.jsonl"
    # WealthMachine's state is its own record, anchored to the Body's constitution: no second plane.
    assert report["planes"]["duplicate_planes"] == []


def test_a_wealthmachine_without_a_receiving_interface_is_unreconciled_not_consistent(tmp_path):
    home, _ = _venture_mission(tmp_path, _organs(tmp_path, recording=False))
    code, report = _observer(home)
    assert code == 0 and report["verdict"] == "UNRECONCILED" and report["contradictions"] == []
    venture = _venture(report)
    assert venture["reconciliation"] == "NO_ORGAN_RECORD" and "no receiving interface" in venture["organ_record_reason"]


@pytest.mark.parametrize("lie, says", [("mission", "has mission_id 'm:elsewhere'"),
                                       ("assessment", "is not the one WealthMachine recorded")])
def test_an_organ_record_that_disagrees_with_the_receipt_is_a_contradiction(tmp_path, lie, says):
    organs = _organs(tmp_path)
    (Path(organs["wmi_root"]) / "src" / "services" / "LIE").write_text(lie)
    home, _ = _venture_mission(tmp_path, organs)
    code, report = _observer(home)
    assert code == 3 and report["verdict"] == "CONTRADICTED"
    assert any(says in c for c in report["contradictions"]), report["contradictions"]


def test_an_unreceipted_assessment_and_a_claim_never_completed_are_reported(tmp_path):
    from events.bridge_state import BridgeState
    from provenance.ledger import sha256_json
    home, mid = _venture_mission(tmp_path, _organs(tmp_path))
    state = workspace(home, mid) / "wealthmachine" / "assessment_state.jsonl"
    extra = BridgeState(str(state), _anchor(home), owner="wealthmachine", legal_principal="alfonso_lopez")
    identity, _ = extra.begin(caller="kernel", operation="venture.assess", key="grant-unwitnessed",
                              body_digest=sha256_json({"n": 1}))
    extra.finish(identity, {"record": {"outcome": "assessment_performed"}, "assessment": {}})
    extra.begin(caller="kernel", operation="venture.assess", key="grant-crashed", body_digest=sha256_json({"n": 2}))
    extra.close()
    code, report = _observer(home)
    assert code == 3
    assert any("'grant-unwitnessed', which no venture.assess receipt witnesses" in c for c in report["contradictions"])
    assert any("'grant-crashed' never completed" in c for c in report["contradictions"])


def test_a_rewritten_or_missing_organ_state_is_a_contradiction(tmp_path):
    home, mid = _venture_mission(tmp_path, _organs(tmp_path))
    state = workspace(home, mid) / "wealthmachine" / "assessment_state.jsonl"
    lines = state.read_text().splitlines()
    forged = json.loads(lines[-1])
    forged["payload"]["payload"]["result"]["record"]["decision"] = "go-forged"
    state.write_text("\n".join(lines[:-1] + [json.dumps(forged)]) + "\n")
    code, report = _observer(home)
    assert code == 3 and any("fails its chain check" in c for c in report["contradictions"])
    state.unlink()
    code, report = _observer(home)
    assert code == 3 and any("is absent" in c for c in report["contradictions"])


def _assess_ctx(tmp_path, grant="grant-1"):
    genesis = SimpleNamespace(payload={"constitution_hash": "sha256:" + "e" * 64})
    journal = SimpleNamespace(ledger=SimpleNamespace(by_type=lambda t: [genesis] if t == "genesis" else []))
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path / "data",),
                             secrets=SecretBroker(tmp_path / "vault.json"), manifest=BUILTINS["venture.assess"][0],
                             deliver_root=tmp_path / "out", journal=journal, mission_id="m:direct", grant_id=grant,
                             authority_ref="sha256:" + "f" * 64, target="deliver:ventures")


def test_wealthmachine_saying_no_stops_the_assessment(tmp_path, monkeypatch):
    organs = _organs(tmp_path)
    monkeypatch.setattr(ventures, "WMI_EFFECT", "external_contact")   # a wider effect than WealthMachine performs
    with pytest.raises(CapabilityError, match="WealthMachine refused the request"):
        ventures.assess(organs, _assess_ctx(tmp_path))
    assert not (tmp_path / "out" / "ventures").exists() or not list((tmp_path / "out" / "ventures").iterdir())


def test_without_a_kernel_grant_nothing_is_correlated_and_the_receipt_says_why(tmp_path):
    out = ventures.assess(_organs(tmp_path), _assess_ctx(tmp_path, grant=""))
    assert out["organ_record"]["record"] is None and "no Kernel grant" in out["organ_record"]["reason"]
    assert not (tmp_path / "ws" / "wealthmachine").exists()


def test_the_same_grant_is_assessed_once(tmp_path):
    organs, ctx = _organs(tmp_path), _assess_ctx(tmp_path)
    first = ventures.assess(organs, ctx)
    again = ventures.assess(organs, ctx)
    assert first["organ_record"]["replayed"] is False and again["organ_record"]["replayed"] is True
    assert again["inputs"]["assessment"] == first["inputs"]["assessment"]


# --- DALEOBANKS -------------------------------------------------------------------------------------------------

def _stub(monkeypatch, entries_for, *, results=None, armed=False):
    def daleobanks(params, ctx, action):
        entries = entries_for(ctx)
        (ctx.workspace / "daleobanks").mkdir(parents=True, exist_ok=True)
        (ctx.workspace / "daleobanks" / "decision_ledger.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in entries))
        return {"results": results or {"x": {"post_id": "dry-1", "dry_run": True}}, "kill_switch_armed": armed,
                "platforms": ["x"], "publish_gated": [],
                "ledger": {"chain_ok": True,
                           "tail": [{k: e[k] for k in ("seq", "event", "payload", "hash")} for e in entries]},
                "ethics": {"approved": True}, "critic": {}}
    monkeypatch.setattr(bridge, "_run", daleobanks)


def _attempt(ctx, aid="a1", **extra):
    return {"platform": "x", "attempt_id": aid, "greg_mission": ctx.mission_id, "greg_grant": ctx.grant_id, **extra}


def test_each_publish_attempt_is_reported_as_the_organ_recorded_it_never_as_verified(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(
        ("publish_attempt", _attempt(ctx)),
        ("publish_gated", _attempt(ctx, reason="disarmed_or_disabled")),
        ("publish_result", _attempt(ctx, dry_run=True, acknowledgment="none_dry_run", publication_verified=False))))
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 0 and report["verdict"] == "CONSISTENT", report["contradictions"]
    [observed] = report["organs"]
    assert observed["reconciliation"] == "RECONCILED" and observed["correlation"] == "metadata"
    [attempt] = observed["attempts"]
    assert attempt["state"] == "REFUSED" and attempt["refused"] == "disarmed_or_disabled"
    assert attempt["publication_verified"] is False


def test_a_provider_acknowledgment_the_receipt_does_not_count_is_a_contradiction(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(
        ("publish_attempt", _attempt(ctx)),
        ("publish_result", _attempt(ctx, dry_run=True, acknowledgment="provider_identifier"))))
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 3 and any("acknowledged by x; the receipt does not count it" in c for c in report["contradictions"])


def test_a_post_counted_while_the_organ_recorded_an_unknown_outcome_is_a_contradiction(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(
        ("publish_attempt", _attempt(ctx)),
        ("external_execution_result", _attempt(ctx, outcome="unknown")),
        ("publish_result", _attempt(ctx, dry_run=False, acknowledgment="unknown_outcome"))),
        results={"x": {"post_id": "123", "dry_run": False}}, armed=True)
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 3 and any("recorded the outcome of attempt a1 as unknown" in c for c in report["contradictions"])


def test_an_attempt_with_no_result_refusal_or_unknown_outcome_is_a_contradiction(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(("publish_attempt", _attempt(ctx)),
                                         ("publish_result", {"platform": "x", "dry_run": True})))
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 3 and any("records no result, refusal or unknown outcome" in c for c in report["contradictions"])


def _verify_mission(tmp_path, monkeypatch, entry_for, *, checks_passed=True):
    from tests.greg_fixtures import mission
    draft_text = "z3-solver 5.1.0.0 is on PyPI, after 5.0.0.0."

    def daleobanks(params, ctx, action):
        entry = entry_for(ctx, draft_text)
        entries = chain(("content_verified", entry))
        (ctx.workspace / "daleobanks").mkdir(parents=True, exist_ok=True)
        (ctx.workspace / "daleobanks" / "decision_ledger.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in entries))
        return {"ethics": {"approved": True, "reasons": []}, "critic": {"blocking_issues": []},
                "firewall": {"risk": 0.0}, "content_verified": {"seq": 1, "hash": entries[0]["hash"],
                                                                "checks_passed": checks_passed}}
    monkeypatch.setattr(bridge, "_run", daleobanks)
    home, key, body_id, data = make_body(tmp_path)
    (data / "post.txt").write_text(draft_text)
    (data / "source.txt").write_text(draft_text)
    mid = "m:verified-draft"
    # The check never passes, so the strategy (the receipted daleobanks.verify action) runs rather than a sensor.
    spec = mission(mid, checks=[note_check("checked", data / "post.txt", "a sentence the draft never contains")],
                   strategies=[{"action_id": "verify-draft", "capability": "daleobanks.verify",
                                "target": "daleobanks:verify",
                                "params": {"draft": str(data / "post.txt"), "source": str(data / "source.txt")},
                                "advances": ["checked"], "rationale": "DALEOBANKS checks the prepared draft"}],
                   capabilities=["daleobanks.verify", "fs.read"], targets=("daleobanks:*", "fs:*"))
    drop(home, signed(key, body_id, "MISSION", spec), "m.json")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(4):
            body.tick(); clock.advance(1)
    return home


def _content_entry(ctx, text, **change):
    return {"content_sha256": hashlib.sha256(text.encode()).hexdigest(), "chars": len(text), "checks_passed": True,
            "ethics_approved": True, "critic_blocking_issues": [], "firewall_risk": 0.0,
            "greg_mission": ctx.mission_id, "greg_grant": ctx.grant_id, **change}


def test_the_organs_content_check_reconciles_with_the_verify_receipt(tmp_path, monkeypatch):
    home = _verify_mission(tmp_path, monkeypatch, _content_entry)
    code, report = _observer(home)
    verified = [o for o in report["organs"] if o["capability"] == "daleobanks.verify"]
    assert verified, report
    assert code == 0 and verified[0]["reconciliation"] == "RECONCILED", report["contradictions"]


def test_an_organ_content_check_of_other_content_is_a_contradiction(tmp_path, monkeypatch):
    home = _verify_mission(tmp_path, monkeypatch,
                           lambda ctx, text: _content_entry(ctx, text, content_sha256="0" * 64))
    code, report = _observer(home)
    assert [o for o in report["organs"] if o["capability"] == "daleobanks.verify"], report
    assert code == 3 and any("verified other content" in c for c in report["contradictions"])


def test_a_live_claim_the_receipt_already_holds_as_a_contradiction_is_not_reported_twice(tmp_path, monkeypatch):
    """The bridge keeps a live post the organ reported while disarmed as ``claimed_live`` under status
    ``ORGAN_CONTRADICTION`` (E.G7). The organ's acknowledgment of it is that same claim, not a second, uncounted
    post."""
    _stub(monkeypatch, lambda ctx: chain(
        ("publish_attempt", _attempt(ctx)),
        ("publish_result", _attempt(ctx, dry_run=False, acknowledgment="provider_identifier"))),
        results={"x": {"post_id": "123", "dry_run": False}}, armed=False)
    code, report = _observer(_publish_mission(tmp_path, real=False))
    [observed] = report["organs"]
    assert observed["receipt_status"] == "ORGAN_CONTRADICTION"
    assert not any("does not count" in c for c in report["contradictions"]), report["contradictions"]
