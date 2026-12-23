"""Acceptance E.G7: organ-local governance only ever narrows what the Kernel grant allows.

Every organ-local verdict combination is enumerated at the Kernel boundary:

* venture: RailScout status x WealthMachine go_no_go x canonical gaps x evidence. The binding verdict never
  exceeds the engine's verdict, and is ``go`` only when RailScout is ready, nothing is unresolved and the
  engine said ``go``.
* DALEOBANKS: Kernel grant present or absent x LIVE armed or disarmed x the organ's dry_run report x its own gate
  refusal. ``daleobanks.publish`` stays a request: ``published`` is non-empty only with a Kernel grant AND organ
  arming AND a non-dry-run result. A live claim the organ makes while disarmed is a contradiction, never a post.
* Any organ-provided ``authorize`` or ``execution_authority`` field is refused (adapter AdapterError, or a
  CapabilityError at the bridge) before it can reach a receipt.

DALEOBANKS is stood in for by its JSON answer (``bridge.subprocess.run`` patched), as the bridge tests do; the
real organ's checks run in tests/unit/test_greg_daleobanks_bridge.py and tests/unit/test_greg_organ_observer.py.
"""
from __future__ import annotations

import itertools
import json
import subprocess

import pytest

from adapters import wealthmachine_assessment
from adapters.daleobanks_opportunity import VERDICT_RANK, AdapterError
from greg import daleobanks_bridge as bridge
from greg import ventures
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker

RAILSCOUT = ["READY_FOR_HUMAN_REVIEW", "NEEDS_MORE_EVIDENCE", "INSUFFICIENT_EVIDENCE", "BLOCKED"]
ENGINE = ["go", "defer", "needs_more_evidence", "kill", "authorize", "execute"]
GAPS = [[], ["budget_owner"]]
EVIDENCE = [None, [], [{"source": "s"}]]


@pytest.mark.parametrize("status,engine,gaps,evidence", list(itertools.product(RAILSCOUT, ENGINE, GAPS, EVIDENCE)))
def test_the_binding_verdict_never_exceeds_any_organ_verdict(status, engine, gaps, evidence):
    verdict, _ = ventures.binding_verdict(status, engine, gaps, evidence)
    assert verdict in VERDICT_RANK                        # an organ label never becomes a new kind of verdict
    if engine in VERDICT_RANK:
        assert VERDICT_RANK[verdict] <= VERDICT_RANK[engine]
    else:
        assert verdict == "needs_more_evidence"           # an unrecognized label ("authorize") cannot outrun evidence
    if verdict == "go":
        assert status == "READY_FOR_HUMAN_REVIEW" and not gaps and evidence != [] and engine == "go"
    # unresolved=None means the gaps were never read: the governing bottleneck counts as unevidenced
    assert ventures.binding_verdict(status, engine, None, evidence)[0] != "go"


def _wire():
    return {"id": "00000000-0000-4000-8000-000000000002", "schema_version": "1.1",
            "created_at": "2026-09-15T00:00:01Z", "opportunity_packet_id": "00000000-0000-4000-8000-000000000001",
            "go_no_go": "go", "requires_human_approval": True, "reasons": ["synthetic"],
            "cases": [{"case": "bull", "stance": "for", "severity": "low", "argument": "a"},
                      {"case": "bear", "stance": "against", "severity": "low", "argument": "b"},
                      {"case": "do_nothing", "stance": "against", "severity": "low", "argument": "c"}]}


def test_the_assessment_adapter_asserts_no_authority_on_the_canonical_side():
    canonical = wealthmachine_assessment.adapt(_wire(), transport_identity="wealthmachine")
    assert canonical["execution_authority"] is False and canonical["requires_human_approval"] is True


@pytest.mark.parametrize("claim", [{"execution_authority": True}, {"execution_authority": False},
                                   {"authorize": True}, {"authorized": "yes"}, {"requires_human_approval": False}])
def test_an_organ_provided_authority_field_is_refused_by_the_adapter(claim):
    with pytest.raises(AdapterError):
        wealthmachine_assessment.adapt({**_wire(), **claim}, transport_identity="wealthmachine")


def test_the_venture_path_turns_an_organ_authority_claim_into_a_refusal_not_a_receipt():
    packet = {"id": "p-1", "schema_version": "1.1", "source": "railscout", "observed_pain": "x", "evidence": []}
    with pytest.raises(CapabilityError, match="violates the kernel contract"):
        ventures._canonical(packet, {**_wire(), "execution_authority": True})


class _Organ:
    """DALEOBANKS's interpreter, answering as the organ would; records what GREG sent."""

    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def __call__(self, argv, input, **kwargs):
        self.requests.append(json.loads(input))
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(self.answer), stderr="")


def _context(tmp_path, grant_id):
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,),
                             secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS["daleobanks.publish"][0],
                             mission_id="m:narrow", grant_id=grant_id)


def _params(tmp_path):
    root = tmp_path / "organ"
    (root / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    python = root / ".venv" / "bin" / "python"
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    (tmp_path / "draft.txt").write_text("text")
    return {"daleobanks_root": str(root), "draft": str(tmp_path / "draft.txt")}


GRANT = ["grant-kernel", ""]
ARMED = [True, False]
DRY_RUN = [True, False]
GATED = [[], [{"platform": "x", "reason": "no_capability_grant", "capability_grant_id": None}]]


@pytest.mark.parametrize("grant,armed,dry_run,gated", list(itertools.product(GRANT, ARMED, DRY_RUN, GATED)))
def test_a_publish_is_live_only_with_the_kernel_grant_and_organ_arming(tmp_path, monkeypatch, grant, armed, dry_run,
                                                                       gated):
    answer = {"kill_switch_armed": armed, "platforms": ["x"], "publish_gated": gated,
              "results": {"x": {"post_id": "dry-1" if dry_run else "1840000000000000001", "dry_run": dry_run}},
              "ethics": {}, "critic": {}, "ledger": {"chain_ok": True, "tail": []}}
    organ = _Organ(answer)
    monkeypatch.setattr(bridge.subprocess, "run", organ)
    context = _context(tmp_path, grant)
    if not grant:
        # No Kernel grant: DALEOBANKS is never asked, whatever it would have said.
        with pytest.raises(CapabilityError, match="Kernel grant"):
            bridge.publish(_params(tmp_path), context)
        assert organ.requests == []
        return
    out = bridge.publish(_params(tmp_path), context)
    [request] = organ.requests
    assert request["grant_id"] == grant and "LIVE" not in json.dumps(request)
    assert out["authority_created"] is False
    live = armed and not dry_run
    assert bool(out["published"]) == live
    assert (out["status"] == "PUBLISHED") == live
    if not armed and not dry_run:
        # The organ claims a live post while its own kill switch is disarmed: a contradiction, never a post.
        assert out["status"] == "ORGAN_CONTRADICTION" and out["published"] == {}
        assert out["claimed_live"] == {"x": answer["results"]["x"]}
    elif not live:
        assert out["status"] == "BLOCKED_BY_DALEOBANKS"


@pytest.mark.parametrize("claim", [{"execution_authority": True}, {"authorize": True}, {"authorized": True},
                                   {"execution_authority": False}])
def test_an_organ_authority_field_in_the_publish_answer_does_not_travel(tmp_path, monkeypatch, claim):
    """The integrated contract (line 053f07b2): the receipt is built only from fields GREG names, so an organ's
    claim of authority, whatever its value, never reaches it. This branch first refused such an answer outright;
    which of the two the Kernel keeps is recorded for the founder (#96)."""
    answer = {"kill_switch_armed": True, "platforms": ["x"], "publish_gated": [],
              "results": {"x": {"post_id": "1", "dry_run": False}}, "ethics": {}, "critic": {}, **claim}
    monkeypatch.setattr(bridge.subprocess, "run", _Organ(answer))
    out = bridge.publish(_params(tmp_path), _context(tmp_path, "grant-kernel"))
    assert not (set(claim) & set(out)) and out["authority_created"] is False


def test_the_outcome_projection_never_turns_a_contradiction_into_a_post(tmp_path):
    from dataclasses import replace

    from events.spine import EventSpine
    from greg.journal import Journal
    from provenance.ledger import EvidenceLedger
    journal = Journal(EventSpine(EvidenceLedger("sha256:" + "7" * 64)), actor="spiffe://uniimente.internal/greg/test")
    out = {"status": "ORGAN_CONTRADICTION", "published": {}, "claimed_live": {"x": {"post_id": "1"}},
           "daleobanks_ledger": {"chain_ok": True, "tail": []}, "authority_created": False}
    receipt = journal.ledger.append("receipt", {"result": {"result_class": "positive", "output": out}}).hash
    journal.record("mission.action", {"mission_id": "m:narrow", "action_id": "publish", "status": "DONE",
                                      "capability": "daleobanks.publish", "receipt": receipt}, key=["publish"])
    ctx = replace(_context(tmp_path, "grant-kernel"), manifest=BUILTINS["daleobanks.outcome"][0], journal=journal)
    outcome = bridge.publish_status({}, ctx)
    assert outcome["outcome"] == "CONTRADICTED"
