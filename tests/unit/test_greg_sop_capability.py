"""A compounding SOP becomes a callable capability, then an organ proposal (directive asks S17.A2, S38.A3, S40.A2).

Registering proposes: attaching stays the founder's signed command, the call crosses the light cone and the Gate, the
capability holds no authority of its own, and the organ proposal creates nothing. The refusals are tested as such: a
procedure that does not compound, a withheld one, a need below the declared count, and one need counted twice.
"""
from __future__ import annotations

import copy
from types import SimpleNamespace

from jsonschema import Draft202012Validator
import json
from pathlib import Path

import pytest

from greg import asks, sop, sop_capability as SC
from greg.body import Body
from greg.capabilities import CapabilityError, CapabilityRegistry
from greg.genesis import FORMED
from tests.greg_fixtures import Clock, drop, make_body, mission, signed, workspace
from tests.unit.test_greg_sop_compounding import achieved, asks as asks_of, closure, note_mission, taught_and_ratified, tick

ROOT = Path(__file__).resolve().parents[2]


def states(journal, cid):
    return [e.payload["state"] for e in journal.replay("capability.state") if e.payload["capability_id"] == cid]


def open_of(journal, kind):
    closed = {e.payload["request_id"] for e in journal.replay("decision.") if e.type != "greg.decision.requested"}
    return [e.payload for e in journal.replay("decision.requested")
            if e.payload["kind"] == kind and e.payload["request_id"] not in closed]


@pytest.fixture
def bench(tmp_path):
    """A journal with one ratified procedure, and what a body does to it (records in the engine's own shapes)."""
    home, _, _, _ = make_body(tmp_path)
    with Body(home) as body:
        j = body.journal
        _, record = taught_and_ratified(j, home)
        registry, n = CapabilityRegistry(), iter(range(1000))

        def run(text, **kw):
            spec = sop.instantiate(record, {"text": text}, mission_id=f"m:run-{next(n)}")
            closure(j, spec, **{"approvals": (), **kw})
            return spec

        def attach(cid):                      # what Body.apply records for the founder's signed command
            registry.set_state(cid, "ATTACHED")
            j.record("capability.state", {"capability_id": cid, "state": "ATTACHED", "by": "founder command",
                                          "command_digest": "sha256:a"}, key=[cid, "attach", next(n)])
        yield SimpleNamespace(j=j, record=record, registry=registry, run=run, attach=attach, home=home,
                              pid=record["procedure_id"], cid=SC.capability_id(record["procedure_id"]),
                              tick=lambda: SC.maintain(j, registry))


def compounding(bench):
    for i in range(sop.MIN_SOP_RUNS):
        bench.run(f"proof {i}")
    assert bench.tick() == [bench.cid]


def call(bench, params, target=None):
    ctx = SimpleNamespace(target=target or "sop:" + bench.pid, mission_id="m:caller")
    return bench.registry.adapters[bench.cid](params, ctx)


# -- registration -------------------------------------------------------------------------------------

@pytest.mark.parametrize("runs", [[], [{}, {}], [{"approvals": ("w",)}] * 3], ids=[
    "no-runs", "two-runs", "interventions-did-not-fall"])
def test_a_procedure_that_does_not_measurably_compound_is_never_registered(bench, runs):
    for i, kw in enumerate(runs):
        bench.run(f"run {i}", **kw)
    assert sop.trend(bench.j)["compounding"] == []
    assert bench.tick() == [] and bench.registry.manifests == {}
    assert not bench.j.replay("capability.registered") and not open_of(bench.j, "CAPABILITY_ATTACH")


def test_an_unratified_proposal_is_never_registered(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    with Body(home) as body:
        for n in range(3):
            closure(body.journal, note_mission(home, f"m:note-{n}", f"done {n}"))
        assert len(sop.propose(body.journal)) == 1
        assert SC.maintain(body.journal, CapabilityRegistry()) == []


def test_a_refuted_procedure_is_never_registered(bench):
    for i in range(3):
        bench.run(f"proof {i}")
    bench.run("bad", verdict="REFUTED")
    assert sop.runnable(bench.j)[bench.pid]["withheld"]
    assert bench.tick() == [] and not bench.j.replay("capability.registered")


def test_a_compounding_procedure_is_registered_as_a_candidate_and_asked_about_once(bench):
    compounding(bench)
    assert bench.registry.state[bench.cid] == "VERIFIED" and states(bench.j, bench.cid) == []
    assert bench.registry.usable(bench.cid) == (False, "state VERIFIED")
    manifest = bench.registry.manifests[bench.cid]
    assert manifest.consequence_class == "read_only" and manifest.filesystem == manifest.network == "none"
    assert manifest.inputs == {"text": "string"} and manifest.credentials == () and manifest.budget_ceiling_usd == 0
    assert manifest.provenance["authority_inherited"] is False and not manifest.provider.startswith(FORMED)
    [event] = bench.j.replay("capability.registered")
    assert event.payload["organ_need"]["threshold"] == SC.ORGAN_NEED_THRESHOLD    # declared before any need counts
    [ask] = open_of(bench.j, "CAPABILITY_ATTACH")
    assert ask["evidence"]["registered"] == [{"capability_id": bench.cid, "state": "VERIFIED"}]
    assert bench.tick() == [] and len(open_of(bench.j, "CAPABILITY_ATTACH")) == 1
    bench.attach(bench.cid)
    bench.tick()
    assert open_of(bench.j, "CAPABILITY_ATTACH") == []


# -- the call -------------------------------------------------------------------------------------------

def test_a_call_drafts_an_exact_unsigned_run_and_refuses_anything_else(bench):
    compounding(bench)
    out = call(bench, {"text": "called"})
    assert out["signed"] is False and out["model_calls"] == 0 and out["authority_created"] is False
    assert sop.instantiates(bench.record, out["mission"]) == {"text": "called"}
    assert call(bench, {"text": "called"})["mission"]["mission_id"] == out["mission"]["mission_id"]
    assert call(bench, {"text": "other"})["mission"]["mission_id"] != out["mission"]["mission_id"]
    for params in ({}, {"text": 3}, {"text": "x", "light_cone": {}}):
        with pytest.raises(CapabilityError, match="capability refused"):
            call(bench, params)
    with pytest.raises(CapabilityError, match="signed target"):
        call(bench, {"text": "x"}, target="sop:another")


@pytest.mark.parametrize("how", ["refuted", "rejected"])
def test_a_withheld_procedure_is_refused_at_once_quarantined_and_never_reattached(bench, how):
    compounding(bench)
    bench.attach(bench.cid)
    if how == "refuted":
        bench.run("bad", verdict="REFUTED")
    else:
        spec = bench.run("disliked")
        target = [e for e in bench.j.replay("mission.achieved") if e.payload["mission_id"] == spec["mission_id"]][0]
        bench.j.record("critique.recorded", {"target_event_id": target.event_id, "verdict": "reject"}, key="c")
    with pytest.raises(CapabilityError, match="withheld"):       # before any tick notices
        call(bench, {"text": "x"})
    assert bench.tick() == [bench.cid] and bench.registry.state[bench.cid] == "QUARANTINED"
    assert bench.tick() == [] and states(bench.j, bench.cid) == ["ATTACHED", "QUARANTINED"]


def test_a_procedure_that_stands_again_returns_to_a_candidate_with_a_fresh_ask(bench):
    compounding(bench)
    bench.attach(bench.cid)
    spec = bench.run("late")

    def appraised(verdict, n):
        bench.j.record("mission.appraised", {"mission_id": spec["mission_id"], "verdict": verdict, "findings": [],
                                             "checks": {c: True for c in sop.REQUIRED_CHECKS}}, key=["again", n])
    appraised("REFUTED", 0)
    bench.tick()
    assert bench.registry.state[bench.cid] == "QUARANTINED"
    appraised("VERIFIED", 1)
    assert bench.tick() == [bench.cid]
    assert bench.registry.state[bench.cid] == "VERIFIED"         # a candidate: the earlier attach is not restored
    assert len(open_of(bench.j, "CAPABILITY_ATTACH")) == 1


def test_a_detached_capability_stays_detached(bench):
    compounding(bench)
    bench.registry.set_state(bench.cid, "DETACHED")
    bench.j.record("capability.state", {"capability_id": bench.cid, "state": "DETACHED", "by": "founder command"}, key="d")
    for i in range(SC.ORGAN_NEED_THRESHOLD):
        bench.run(f"need {i}")
    assert bench.tick() == [] and bench.registry.state[bench.cid] == "DETACHED"
    assert open_of(bench.j, "CAPABILITY_ATTACH") == [] and not bench.j.replay("sop.organ_proposed")


def test_a_restored_registration_that_no_longer_names_the_ratified_workflow_is_quarantined(bench):
    compounding(bench)
    bench.attach(bench.cid)
    again = CapabilityRegistry()
    SC.restore(again, bench.j)
    assert again.state == {bench.cid: "ATTACHED"}
    forged = copy.deepcopy(bench.registry.manifests[bench.cid].to_dict())
    assert SC._bound(forged, bench.record)
    for change in ({"consequence_class": "internal_write"}, {"capability_id": "procedure.other"},
                   {"provenance": {**forged["provenance"], "workflow_digest": "sha256:other"}}):
        assert not SC._bound({**forged, **change}, bench.record)
    assert not SC._bound(forged, None)


# -- the organ proposal ----------------------------------------------------------------------------------

def test_below_the_declared_need_there_is_no_organ_proposal(bench):
    compounding(bench)
    bench.attach(bench.cid)
    for i in range(SC.ORGAN_NEED_THRESHOLD - 1):
        bench.run(f"need {i}")
    bench.tick()
    need = SC.needs(bench.j, bench.pid)
    assert len(need["independent"]) == SC.ORGAN_NEED_THRESHOLD - 1 and need["met"] is False
    assert not bench.j.replay("sop.organ_proposed") and not open_of(bench.j, "ORGAN_PROPOSAL")


def test_one_need_is_never_counted_twice(bench):
    compounding(bench)
    bench.attach(bench.cid)
    for _ in range(SC.ORGAN_NEED_THRESHOLD):
        bench.run("the same need")
    bench.run("proof 0")                                         # a need already met before the declaration
    bench.tick()
    need = SC.needs(bench.j, bench.pid)
    assert len(need["independent"]) == 1 and len(need["repeats"]) == SC.ORGAN_NEED_THRESHOLD
    assert not bench.j.replay("sop.organ_proposed")


def test_unverified_and_inexact_runs_are_no_need(bench):
    compounding(bench)
    bench.attach(bench.cid)
    spec = sop.instantiate(bench.record, {"text": "widened"}, mission_id="m:widened")
    spec["light_cone"]["budget_usd"] = 5.0
    closure(bench.j, spec, approvals=())
    bench.run("waiting", verdict="UNAVAILABLE")
    assert SC.needs(bench.j, bench.pid)["independent"] == []


def test_the_threshold_is_the_one_declared_on_the_ledger(bench, monkeypatch):
    compounding(bench)
    bench.attach(bench.cid)
    monkeypatch.setattr(SC, "ORGAN_NEED_THRESHOLD", 1)            # moved after the declaration: it changes nothing
    bench.run("need 0")
    bench.tick()
    assert SC.needs(bench.j, bench.pid)["threshold"] == 5 and not bench.j.replay("sop.organ_proposed")


def test_the_declared_need_proposes_one_organ_and_creates_nothing(bench):
    compounding(bench)
    needs = [bench.run(f"need {i}")["mission_id"] for i in range(SC.ORGAN_NEED_THRESHOLD)]
    bench.tick()
    assert not bench.j.replay("sop.organ_proposed")               # the capability itself is not even attached
    bench.attach(bench.cid)
    before = (sorted(p.name for p in (ROOT / "organs").iterdir()), dict(bench.registry.state))
    bench.tick()
    bench.tick()
    [event] = bench.j.replay("sop.organ_proposed")
    assert [n["mission_id"] for n in event.payload["independent_needs"]] == needs
    assert event.payload["authority_created"] is False and event.payload["state"] == "PROPOSED"
    draft = event.payload["manifest"]
    Draft202012Validator(json.loads(SC.MANIFEST_SCHEMA.read_text())).validate(draft)
    assert draft["status"] == "planned" and draft["unresolved"]
    assert draft["authority"] == {"max_consequence_class": "read_only", "external_actions_require_kernel_gate": True,
                                  "may_self_promote": False}
    [ask] = open_of(bench.j, "ORGAN_PROPOSAL")
    assert ask["authority_requested"] == {"authority": "none", "spend": "none"}
    assert "no organ" in asks.ANSWER_ONLY_RECORDS["ORGAN_PROPOSAL"]
    assert not bench.j.replay("ask.wording_withheld")
    assert before == (sorted(p.name for p in (ROOT / "organs").iterdir()), dict(bench.registry.state))
    bench.run("bad", verdict="REFUTED")
    bench.tick()
    assert open_of(bench.j, "ORGAN_PROPOSAL") == []               # a withheld procedure takes its proposal back


def test_inputs_a_taught_run_already_used_are_that_need_again(bench):
    """The runs that taught the procedure are earlier needs, though they carry no slots of their own."""
    compounding(bench)
    bench.attach(bench.cid)
    taught = bench.record["workflow"]["slots"]["text"]["examples"]
    assert len(taught) == 3
    for text in taught:
        bench.run(text)
    for i in range(SC.ORGAN_NEED_THRESHOLD - 1):
        bench.run(f"need {i}")
    bench.tick()
    need = SC.needs(bench.j, bench.pid)
    assert len(need["independent"]) == SC.ORGAN_NEED_THRESHOLD - 1 and len(need["repeats"]) == len(taught)
    assert not bench.j.replay("sop.organ_proposed")


def test_a_procedure_that_stopped_compounding_proposes_no_organ(bench):
    compounding(bench)
    bench.attach(bench.cid)
    for i in range(SC.ORGAN_NEED_THRESHOLD):
        bench.run(f"need {i}", approvals=("w", "x"))              # interventions are back above the taught runs'
    bench.tick()
    assert SC.needs(bench.j, bench.pid)["met"] and not sop.runnable(bench.j)[bench.pid]["withheld"]
    assert sop.trend(bench.j)["compounding"] == []
    assert not bench.j.replay("sop.organ_proposed") and not open_of(bench.j, "ORGAN_PROPOSAL")


@pytest.mark.parametrize("answered", [False, True], ids=["unanswered", "answered"])
def test_an_organ_ask_follows_the_attach_and_returns_only_if_it_was_never_answered(bench, answered):
    compounding(bench)
    bench.attach(bench.cid)
    for i in range(SC.ORGAN_NEED_THRESHOLD):
        bench.run(f"need {i}")
    bench.tick()
    [first] = open_of(bench.j, "ORGAN_PROPOSAL")
    if answered:
        bench.j.record("decision.answered", {"request_id": first["request_id"], "mission_id": None, "answer": "reject",
                                             "reason": "", "command_digest": "sha256:no"}, key=first["request_id"])
    bench.registry.set_state(bench.cid, "DETACHED")
    bench.tick()
    assert open_of(bench.j, "ORGAN_PROPOSAL") == []               # no organ is asked about for a detached capability
    bench.registry.set_state(bench.cid, "ATTACHED")
    bench.tick()
    bench.tick()
    again = open_of(bench.j, "ORGAN_PROPOSAL")
    assert again == [] if answered else [a["request_id"] != first["request_id"] for a in again] == [True]
    assert len(bench.j.replay("sop.organ_proposed")) == 1


# -- the whole path on a booted body: signed commands, the light cone, the Gate, the separate appraiser ------

def calling(mid, pid, text, *, capability=None, **kw):
    """A mission that calls the procedure and closes on the draft the Gate's receipt holds."""
    cid = SC.capability_id(pid)
    return mission(mid, checks=[{"check_id": "drafted", "description": "an unsigned run was drafted",
                                 "sensor": {"capability": "pipeline.inspect", "target": "pipeline:draft",
                                            "params": {"action_id": "draft", "field": "signed", "type": "boolean"}},
                                 "predicate": {"op": "equals", "field": "value", "value": False}}],
                   strategies=[{"action_id": "draft", "capability": cid, "params": {"text": text},
                                "target": "sop:" + pid, "advances": ["drafted"], "rationale": "draft one run"}],
                   capabilities=["pipeline.inspect", capability or cid], targets=("pipeline:*", "sop:*"),
                   ceiling="read_only", **kw)


def test_the_whole_path_on_a_body_from_taught_runs_to_an_organ_proposal(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()

    def sign(kind, payload, ticks=4):
        drop(home, signed(key, body_id, kind, payload, now=clock.now))
        tick(body, clock, ticks)

    def appraised(mid):
        return [e.payload for e in body.journal.replay("mission.appraised") if e.payload["mission_id"] == mid][-1]

    def actions(mid):
        return [e.payload for e in body.journal.replay("mission.action") if e.payload["mission_id"] == mid]
    try:
        for n in range(3):
            sign("MISSION", note_mission(home, f"m:taught-{n}", f"done {n}"), 3)
            [ask] = asks_of(body, f"m:taught-{n}")
            sign("DECISION", {"request_id": ask["request_id"], "answer": "approve"})
        [proposal] = [e.payload for e in body.journal.replay("sop.proposed")]
        pid = proposal["procedure_id"]
        cid = SC.capability_id(pid)
        sign("SOP_RATIFY", {"procedure_id": pid, "pre_approve": ["w"]}, 1)
        record = sop.ratified(body.journal)[pid]["record"]

        def sop_run(text):
            spec = sop.instantiate(record, {"text": text}, now=clock.now)
            sign("MISSION", spec)
            assert achieved(body, spec["mission_id"]) and appraised(spec["mission_id"])["verdict"] == "VERIFIED"
        for n in range(3):
            assert cid not in body.registry.manifests
            sop_run(f"proof {n}")
        assert body.registry.state[cid] == "VERIFIED"

        # registered is not attached: a mission that names it, even one that pre-authorizes auto_attach, waits
        sign("MISSION", calling("m:early", pid, "early", auto_attach=True))
        assert body.registry.state[cid] == "VERIFIED" and not achieved(body, "m:early")
        assert not [a for a in actions("m:early") if a["status"] == "DONE"]

        sign("CAPABILITY_ATTACH", {"capability_id": cid})
        assert body.registry.state[cid] == "ATTACHED" and achieved(body, "m:early")
        [done] = actions("m:early")
        receipt = body.ledger.find(done["receipt"])
        assert done["capability"] == cid and receipt.record_type == "receipt" and receipt.payload["grant_id"]
        assert appraised("m:early")["verdict"] == "VERIFIED", appraised("m:early")

        # outside the light cone the attached capability is not callable
        sign("MISSION", calling("m:outside", pid, "outside", capability="fs.read"))
        assert not achieved(body, "m:outside") and not [a for a in actions("m:outside") if a["status"] == "DONE"]

        # the draft ran nothing; signed by the founder it is an ordinary run of the procedure
        draft = receipt.payload["result"]["output"]["mission"]
        assert draft["mission_id"] not in body.engine.book.missions and not workspace(home, draft["mission_id"]).exists()
        sign("MISSION", draft)
        assert appraised(draft["mission_id"])["verdict"] == "VERIFIED"
        assert (workspace(home, draft["mission_id"]) / "n.txt").read_text() == "early"

        body.close()                                              # a restart keeps the attach, from the ledger alone
        body = Body(home, clock=clock).open()
        body.boot()
        assert body.registry.state[cid] == "ATTACHED"

        for n in range(3):
            sop_run(f"need {n}")
        sop_run("need 0")                                         # the same need again
        assert not body.journal.replay("sop.organ_proposed")
        sop_run("need 3")
        [organ] = [e.payload for e in body.journal.replay("sop.organ_proposed")]
        assert len(organ["independent_needs"]) == 5 and len(organ["repeats_not_counted"]) == 1
        [ask] = open_of(body.journal, "ORGAN_PROPOSAL")
        attached = {c for c, s in body.registry.state.items() if s == "ATTACHED"}
        sign("DECISION", {"request_id": ask["request_id"], "answer": "approve"}, 2)
        assert {c for c, s in body.registry.state.items() if s == "ATTACHED"} == attached   # an answer only records
        assert body.journal.replay("mission.registered")[-1].payload["mission_id"].startswith("m:" + pid)
        assert body.ledger.verify_chain()[0]
    finally:
        body.close()


def test_the_appraiser_refutes_a_registration_the_ledger_does_not_support(tmp_path):
    """A registration row written by hand is no compounding procedure, whatever its attach says."""
    home, _, _, _ = make_body(tmp_path)
    with Body(home) as body:
        j = body.journal
        _, record = taught_and_ratified(j, home)
        spec = sop.instantiate(record, {"text": "only one"}, mission_id="m:one")
        closure(j, spec, approvals=())
        event = j.record("capability.registered", {"manifest": SC.manifest_for(record).to_dict(), "state": "VERIFIED",
                                                   "origin": {"kind": "sop", "runs": ["m:one"]}}, key="forged")
        position = j.positions("")
        finding = SC.registration_finding(j, event, lambda e: position[e.event_id], lambda e, kind: True)
        assert "SOP_RATIFY" in finding                            # no accepted command stands behind this ratification
        j.record("command.accepted", {"digest": "sha256:ratify", "kind": "SOP_RATIFY", "envelope": {
            "kind": "SOP_RATIFY", "body": {"procedure_id": record["procedure_id"]}}}, key="late")
        assert "SOP_RATIFY" in SC.registration_finding(j, event, lambda e: position.get(e.event_id, 1 << 60),
                                                       lambda e, kind: True)      # accepted after it: too late
        event = j.record("capability.registered", {**event.payload, "at": "later"}, key="forged-2")
        position = j.positions("")
        assert "fewer than 3 verified runs" in SC.registration_finding(
            j, event, lambda e: position[e.event_id], lambda e, kind: True)
        assert "SOP_RATIFY" in SC.registration_finding(j, event, lambda e: position[e.event_id], lambda e, kind: False)
        for mid in ("m:two", "m:three"):
            closure(j, sop.instantiate(record, {"text": mid}, mission_id=mid), approvals=())

        def finding_for(runs, key):
            event = j.record("capability.registered", {"manifest": SC.manifest_for(record).to_dict(),
                                                       "state": "VERIFIED", "origin": {"kind": "sop", "runs": runs}}, key=key)
            position = j.positions("")
            return SC.registration_finding(j, event, lambda e: position[e.event_id], lambda e, kind: True)
        assert finding_for(["m:one", "m:two", "m:three"], "supported") is None
        assert "fewer than 3 verified runs" in finding_for(["m:one", "m:two", "m:note-0"], "a-taught-run-is-no-sop-run")
        assert "fewer than 3 verified runs" in finding_for(["m:one", "m:two", "m:never"], "a-run-never-made")
