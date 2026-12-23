"""Section 13 rehearsal on a real body: a standing pilot-decision mission through GREG's mission path.

A founder-signed standing mission watches a folder of evidence packets. The first decision is CONDITIONAL
(a flag alone proves no remaining work). The buyer's reconciliation arrives and a new decision supersedes it:
WALK_AWAY. A replayed reconciliation and a new logo on the original report change nothing and deliver
nothing. Every delivery is re-derived by the independent appraiser; an edited decision file is refuted.
Synthetic fixture (test key, no network); nothing is sent, billed or contacted.
"""
import json
from pathlib import Path
import shutil

import pytest

from foundry.systems import seed
from greg import pilots
from greg.body import Body, Layout
from greg.capabilities import CapabilityError
from greg.missions import OUTAGE_LIMIT, outage_delay
from greg.pilot_underwriting import underwrite
from greg.recovery import restore_body
from greg.templates import pilot_decision
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_briefs import _brief_mission, github, repo  # noqa: F401 (pytest fixtures)


def record(**extra):
    loads = [{"load_id": f"L{i:02d}", "exception": i <= 12} for i in range(1, 21)]
    return {"kind": "pilot.record", "event_id": "ev-record-1", "loads": loads, "value_per_case_cents": 5000,
            "fee_cents": 50000, "delivery_cost_cents": 18000, **extra}


RECON = {"kind": "incumbent.reconciliation", "event_id": "ev-recon-1",
         "resolved_load_ids": [f"L{i:02d}" for i in range(1, 11)]}


def _tick(body, clock, n=1, seconds=30):
    states = []
    for _ in range(n):
        clock.advance(seconds)
        states.append(body.tick()["missions"][0]["state"])
    return states


def _decisions(home):
    folder = Layout(home).home / "deliveries" / "pilots"
    return sorted(folder.glob("pilot-*.json"), key=lambda p: p.stat().st_mtime_ns) if folder.is_dir() else []


def test_a_standing_pilot_decision_walks_away_when_the_buyer_already_solved_it(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    spec = pilot_decision(packets_dir=str(packets), standing=True, preauthorize_delivery=True, cadence_seconds=60)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()

    assert _tick(body, clock, 2) == ["ACTED", "HOLDING"]
    first, = _decisions(home)
    doc = json.loads(first.read_text())
    assert doc["decision"]["verdict"] == "CONDITIONAL" and doc["supersedes"] is None
    assert body.journal.replay("mission.appraised")[-1].payload["verdict"] == "VERIFIED"

    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    assert _tick(body, clock, 2, seconds=90) == ["ACTED", "HOLDING"]
    old, new = _decisions(home)
    assert old == first and json.loads(old.read_text()) == doc, "the earlier decision was edited"
    walk = json.loads(new.read_text())
    assert walk["decision"]["verdict"] == "WALK_AWAY" and walk["supersedes"] == first.name
    e = walk["decision"]["economics"]
    assert (e["eligible_load_ids"], e["buyer_net_cents"], e["our_contribution_cents"], e["cash_collected_cents"]) \
        == (["L11", "L12"], -40000, 32000, 0)
    judged = [x.payload["verdict"] for x in body.journal.replay("mission.appraised")]
    assert judged[-1] == "VERIFIED"

    # The same reconciliation replayed, and a new logo on the report: the basis is unchanged, nothing is re-decided.
    (packets / "03-reconciliation-replay.json").write_text(json.dumps({**RECON, "note": "replayed"}))
    (packets / "01-record.json").write_text(json.dumps(record(report={"logo": "v2"})))
    acted_before = len([x for x in body.journal.replay("mission.action") if x.payload["status"] == "DONE"])
    _tick(body, clock, 2, seconds=90)
    assert len(_decisions(home)) == 2
    assert len([x for x in body.journal.replay("mission.action") if x.payload["status"] == "DONE"]) == acted_before

    body.close()


def test_a_decision_edited_after_delivery_is_refuted(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    assert _tick(body, clock, 2)[:2] == ["ACTED", "ACHIEVED"]
    mid = next(iter(body.engine.book.missions))
    assert body.journal.replay("mission.appraised")[-1].payload["verdict"] == "VERIFIED"
    path, = _decisions(home)
    tampered = json.loads(path.read_text())
    tampered["decision"]["verdict"] = "PROPOSE"
    path.write_text(json.dumps(tampered))
    verdict = body.appraise(mid)
    assert verdict["verdict"] == "REFUTED"
    assert any("differs from the underwriting" in f for f in verdict["findings"]), verdict["findings"]
    body.close()


def test_conflicting_evidence_is_never_decided(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    (packets / "03-conflict.json").write_text(json.dumps({**RECON, "resolved_load_ids": ["L01"]}))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    _tick(body, clock, 3)
    assert _decisions(home) == []
    body.close()


# -- a worker replaced halfway through the decision (section 13) ----------------------------------------------------
# The body dies inside pilot.decide after the Consequence Gate claimed the dispatch: either before the decision file
# was written or after it, and before any receipt. A fresh body opens on the same home. The dispatch is never run
# blindly a second time: one RECONCILIATION question, and the decision file exists at most once whatever the answer.
# The appraiser certifies only what a receipt proves; a founder's word alone never makes a delivery VERIFIED.


class Died(BaseException):
    """The process stopped inside the worker: no handler in the body or the Gate runs (as with SIGKILL)."""


@pytest.mark.parametrize("wrote, answer, dispatches, files, achieved, verdict", [
    (False, "reconcile_not_executed", 2, 1, True, "VERIFIED"),   # truthful: retried once, decided once
    (False, "reconcile_executed", 1, 0, False, "REFUTED"),       # untruthful: no file, the claim is not believed
    (True, "reconcile_executed", 1, 1, True, "REFUTED"),         # truthful, but no receipt proves the delivery
    (True, "reconcile_not_executed", 1, 1, True, "VERIFIED"),    # untruthful: re-observation sees it decided
])
def test_a_worker_replaced_mid_decision_never_decides_twice(tmp_path, monkeypatch, wrote, answer, dispatches, files,
                                                           achieved, verdict):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)))
    real, calls = pilots.pilot_decide, []

    def dies_once(params, ctx):
        calls.append(1)
        if len(calls) == 1:
            if wrote:
                real(params, ctx)
            raise Died()
        return real(params, ctx)
    monkeypatch.setattr(pilots, "pilot_decide", dies_once)

    clock = Clock()
    with pytest.raises(Died):
        with Body(home, clock=clock) as body:
            body.boot()
            _tick(body, clock, 4)

    with Body(home, clock=clock) as body:                       # the replacement worker
        _tick(body, clock, 3)
        asked = [e.payload for e in body.journal.replay("decision.requested") if e.payload["kind"] == "RECONCILIATION"]
        assert len(asked) == 1 and len(calls) == 1, "one question and no blind retry"
        drop(home, signed(key, body_id, "DECISION", {"request_id": asked[0]["request_id"], "answer": answer}))
        _tick(body, clock, 4)
        mission_state = next(iter(body.engine.book.missions.values())).status
        appraised = [e.payload["verdict"] for e in body.journal.replay("mission.appraised")]
        proposals = {e.payload["proposal_id"] for e in body.journal.replay("mission.dispatching")
                     if e.payload.get("action_id") == "decide-pilot"}
        claims = [r for r in body.ledger.by_type("grant_dispatch") if r.payload.get("proposal_id") in proposals]
    assert len(calls) == dispatches and len(_decisions(home)) == files
    assert len(claims) == dispatches, "every dispatch has exactly one Gate claim"
    assert (mission_state == "ACHIEVED") == achieved
    assert appraised and appraised[-1] == verdict
    if files:
        doc = json.loads(_decisions(home)[0].read_text())
        assert doc["decision"]["verdict"] == "WALK_AWAY" and doc["decision"]["economics"]["cash_collected_cents"] == 0


# -- a STOP after the read and before the write, then a restore from an older checkpoint (section 13) ---------------
# The buyer's reconciliation arrives; the founder's STOP lands while the pilot.status sensor reads it, before
# pilot.decide could write. Nothing is written. The disk is then lost and the body restored from a checkpoint taken
# before the reconciliation: it comes back held, decides nothing until the founder's signed resume, and then writes
# the new decision exactly once, naming the restored earlier decision it supersedes.

def test_a_stop_after_the_read_writes_nothing_and_a_restore_from_an_older_checkpoint_decides_once(tmp_path,
                                                                                                monkeypatch):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), standing=True,
                                                               preauthorize_delivery=True, cadence_seconds=60)))
    store = tmp_path / "offsite"
    store.mkdir()
    real_status, real_decide, decides = pilots.pilot_status, pilots.pilot_decide, []

    def decide(params, ctx):
        decides.append(1)
        return real_decide(params, ctx)
    monkeypatch.setattr(pilots, "pilot_decide", decide)

    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        assert _tick(body, clock, 2) == ["ACTED", "HOLDING"]
    checkpoint = seed.make_seed(home, store)                    # the older checkpoint: CONDITIONAL delivered
    first, = _decisions(home)

    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))

    def status_then_stop(params, ctx):                          # the founder's STOP lands during the read
        out = real_status(params, ctx)
        if not out["decided"]:
            Layout(home).stop_file.write_text("founder STOP between the read and the write")
        return out
    monkeypatch.setattr(pilots, "pilot_status", status_then_stop)
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(3):
            clock.advance(90)
            turn = body.tick()
            assert turn.get("stopped") is True and turn["missions"][0]["state"] == "NOT_STEPPED", turn
    assert len(decides) == 1 and _decisions(home) == [first], "a STOP after the read admits no write"

    monkeypatch.setattr(pilots, "pilot_status", real_status)
    shutil.rmtree(home)                                         # the disk is lost
    clock.advance(60)
    restore_body(store, checkpoint["seed"], home, clock=clock)
    with Body(home, clock=clock) as body:
        body.boot()
        clock.advance(1)
        assert body.tick().get("paused") is True, "a restored body acts on nothing before the founder resumes it"
        assert len(decides) == 1
        body.apply(signed(key, body_id, "BODY_RESUME", {}, now=clock()))
        assert _tick(body, clock, 3, seconds=90) == ["ACTED", "HOLDING", "HOLDING"]
        assert body.journal.replay("mission.appraised")[-1].payload["verdict"] == "VERIFIED"
    assert len(decides) == 2
    restored, walk = _decisions(home)
    assert restored.name == first.name
    doc = json.loads(walk.read_text())
    assert doc["decision"]["verdict"] == "WALK_AWAY" and doc["supersedes"] == first.name


# -- an unreadable operation record stays in reconciliation (section 13) ---------------------------------------------
# The body dies inside pilot.decide after writing the file; the Gate's record of that dispatch names no result class
# (appended by hand: not one the Gate writes). The restarted body cannot read whether the decision ran: it is UNCERTAIN
# and asked about, never recorded done or refused, never dispatched again, and the mission does not close on it.

def test_an_unreadable_operation_record_stays_in_reconciliation_and_nothing_runs_again(tmp_path, monkeypatch):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)))
    real, calls = pilots.pilot_decide, []

    def writes_then_dies(params, ctx):
        calls.append(1)
        real(params, ctx)
        raise Died()
    monkeypatch.setattr(pilots, "pilot_decide", writes_then_dies)
    clock = Clock()
    with pytest.raises(Died):
        with Body(home, clock=clock) as body:
            body.boot()
            _tick(body, clock, 3)
    with Body(home, clock=clock) as body:
        [intent] = [e.payload for e in body.journal.replay("mission.dispatching")]
        [claim] = [r for r in body.ledger.by_type("grant_dispatch") if r.payload["proposal_id"] == intent["proposal_id"]]
        assert not [r for r in body.ledger.by_type("receipt") if r.payload.get("grant_id") == claim.payload["grant_id"]]
        body.ledger.append("receipt", {"action_id": "unclassed", "witness_id": claim.payload["witness_id"],
                                       "grant_id": claim.payload["grant_id"],
                                       "result": {"observed_outcome": "half done"}})
    monkeypatch.setattr(pilots, "pilot_decide", real)
    with Body(home, clock=clock) as body:
        states = _tick(body, clock, 4)
        acts = [e.payload for e in body.journal.replay("mission.action")]
        asked = [e.payload["kind"] for e in body.journal.replay("decision.requested")]
        appraised = body.journal.replay("mission.appraised")
    assert "ACHIEVED" not in states and not appraised
    assert [a["status"] for a in acts] == ["UNCERTAIN"] and "result class None" in acts[0]["reasons"][0]
    assert asked == ["RECONCILIATION"]
    assert len(calls) == 1 and len(_decisions(home)) == 1


# -- an unrelated mission completes during the pilot's dependency outage (section 13) --------------------------------
# The decision's dependency is down: every pilot.decide call fails as unavailable. An engineering-brief mission on
# the same body, sharing nothing with the pilot but the body, is delivered and VERIFIED meanwhile. The pilot mission
# decides nothing during the outage, and decides exactly once after it ends.

def test_an_independent_brief_completes_while_the_pilot_dependency_is_down(tmp_path, monkeypatch, repo, github):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    pilot = pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)
    brief = _brief_mission(repo, preauthorize_delivery=True)
    drop(home, signed(key, body_id, "MISSION", pilot), "pilot.json")
    drop(home, signed(key, body_id, "MISSION", brief), "brief.json")
    real, calls = pilots.pilot_decide, []

    def unavailable(params, ctx):
        calls.append(1)
        raise CapabilityError("underwriting dependency unavailable (outage)", failure_class="transient")
    monkeypatch.setattr(pilots, "pilot_decide", unavailable)

    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(6):
            clock.advance(30)
            body.tick()
        book = body.engine.book.missions
        assert book[brief["mission_id"]].status == "ACHIEVED"
        assert book[pilot["mission_id"]].status != "ACHIEVED" and _decisions(home) == []
        verdicts = {e.payload["mission_id"]: e.payload["verdict"] for e in body.journal.replay("mission.appraised")}
        assert verdicts[brief["mission_id"]] == "VERIFIED"
        assert calls, "the pilot tried its dependency during the outage"

        monkeypatch.setattr(pilots, "pilot_decide", real)        # the outage ends
        for _ in range(12):
            clock.advance(120)
            body.tick()
            if body.engine.book.missions[pilot["mission_id"]].status == "ACHIEVED":
                break
        state = body.engine.book.missions[pilot["mission_id"]]
        asked = [e.payload for e in body.journal.replay("decision.requested")
                 if e.payload["mission_id"] == pilot["mission_id"]]
        verdicts = {e.payload["mission_id"]: e.payload["verdict"] for e in body.journal.replay("mission.appraised")}
    assert state.status == "ACHIEVED" and verdicts[pilot["mission_id"]] == "VERIFIED"
    assert [a["kind"] for a in asked] == [], "an outage is not a failed strategy: nobody is asked for a new one"
    walk, = _decisions(home)
    assert json.loads(walk.read_text())["decision"]["verdict"] == "WALK_AWAY"


def test_a_pilot_dependency_that_stays_down_stops_being_retried_and_the_founder_is_asked(tmp_path, monkeypatch):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    pilot = pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)
    drop(home, signed(key, body_id, "MISSION", pilot))
    calls = []

    def unavailable(params, ctx):
        calls.append(1)
        raise CapabilityError("underwriting dependency unavailable (outage)", failure_class="transient")
    monkeypatch.setattr(pilots, "pilot_decide", unavailable)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(40):
            clock.advance(600)
            body.tick()
        acts = [e.payload for e in body.journal.replay("mission.action")]
        asked = [e.payload["kind"] for e in body.journal.replay("decision.requested")]
    assert len(calls) == OUTAGE_LIMIT and [a["failure_class"] for a in acts] == ["transient"] * OUTAGE_LIMIT
    assert [a["retry"]["retry_in_seconds"] for a in acts] == [outage_delay(n) for n in range(1, OUTAGE_LIMIT)] + [None]
    assert asked == ["NO_STRATEGY"] and _decisions(home) == []


# -- transfer to a second, materially different case: warranty claims (section 13) -----------------------------------
# The same capabilities, template, appraiser and mission path, unchanged, decide a warranty-claims pilot: 30 claims,
# 9 flagged, the manufacturer's own RMA system had already closed 3. Six remain, $80 each recovered, against a $300
# fee and $120 delivery cost: both parties gain, so the decision is PROPOSE (the founder decides whether to offer).
# The only change the transfer needed was the unit name in the underwriting (cases instead of loads).

def warranty_record(**extra):
    claims = [{"case_id": f"W{i:03d}", "exception": i % 10 in (1, 4, 7)} for i in range(1, 31)]
    return {"kind": "pilot.record", "event_id": "wr-record-1", "cases": claims, "value_per_case_cents": 8000,
            "fee_cents": 30000, "delivery_cost_cents": 12000, **extra}


WARRANTY_RECON = {"kind": "incumbent.reconciliation", "event_id": "wr-rma-1", "resolved_case_ids": ["W001", "W004", "W007"]}


def test_the_pilot_path_transfers_unchanged_to_a_warranty_claims_case(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "warranty"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(warranty_record()))
    (packets / "02-rma.json").write_text(json.dumps(WARRANTY_RECON))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), preauthorize_delivery=True)))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        assert _tick(body, clock, 2)[:2] == ["ACTED", "ACHIEVED"]
        assert body.journal.replay("mission.appraised")[-1].payload["verdict"] == "VERIFIED"
    path, = _decisions(home)
    decision = json.loads(path.read_text())["decision"]
    e = decision["economics"]
    assert decision["verdict"] == "PROPOSE"
    assert (e["flagged"], e["resolved_by_incumbent"], e["eligible"]) == (9, 3, 6)
    assert (e["buyer_net_cents"], e["our_contribution_cents"], e["cash_collected_cents"]) == (18000, 18000, 0)
    assert e["eligible_case_ids"] == ["W011", "W014", "W017", "W021", "W024", "W027"]
    assert decision["mutual_fee_range"] == {"min_exclusive_cents": 12000, "max_exclusive_cents": 48000}


def test_a_reconciliation_in_another_unit_than_its_record_is_refused():
    from greg.pilot_underwriting import UnderwritingError, underwrite
    with pytest.raises(UnderwritingError, match="names"):
        underwrite([warranty_record(), RECON])
    with pytest.raises(UnderwritingError, match="exactly one"):
        underwrite([{**warranty_record(), "loads": []}])


# Section 13, the organ legs: when the decision changes, everything prepared from the old one follows it.
# WealthMachine's recommendation is revised, the DALEOBANKS draft is corrected, the venture cell's outreach step is
# cancelled and the treasury shows zero. Dependents are read, never edited; GREG contacts no one.

def _dependents(folder, basis):
    folder.mkdir(exist_ok=True)
    (folder / "draft-announce.json").write_text(json.dumps(
        {"kind": "draft", "basis": basis, "organ": "DALEOBANKS",
         "text": "We are piloting proof-of-delivery exception resolution for a Tampa Bay brokerage."}))
    (folder / "outreach-step-1.json").write_text(json.dumps(
        {"kind": "outreach", "basis": basis, "organ": "venture-cell", "step": "email the brokerage's ops lead"}))
    (folder / "commitment-fee.json").write_text(json.dumps(
        {"kind": "commitment", "basis": basis, "organ": "PumpStation", "amount_cents": 50000}))


def _consequences(home):
    folder = Layout(home).home / "deliveries" / "pilots"
    return sorted(folder.glob("consequences-*.json"), key=lambda p: p.stat().st_mtime_ns)


def test_a_reversed_decision_revises_the_recommendation_corrects_drafts_cancels_outreach_and_zeroes_treasury(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    packets, deps = data / "pilot", data / "dependents"
    packets.mkdir()
    deps.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    spec = pilot_decision(packets_dir=str(packets), dependents_dir=str(deps), standing=True,
                          preauthorize_delivery=True, cadence_seconds=60)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    assert _tick(body, clock, 2) == ["ACTED", "HOLDING"]
    first, = _decisions(home)

    # Drafts, an outreach step and a fee commitment are prepared from the CONDITIONAL decision.
    _dependents(deps, first.name)
    before = {p.name: p.read_bytes() for p in deps.iterdir()}
    assert _tick(body, clock, 2, seconds=90) == ["ACTED", "HOLDING"]
    doc = json.loads(_consequences(home)[-1].read_text())
    assert {r["kind"]: r["disposition"] for r in doc["dependents"]} == \
        {"draft": "corrected", "outreach": "cancelled", "commitment": "zeroed"}

    # The buyer's reconciliation arrives: the decision reverses and everything follows it.
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    assert _tick(body, clock, 2, seconds=90) == ["ACTED", "HOLDING"]
    _, walk = _decisions(home)
    doc = json.loads(_consequences(home)[-1].read_text())
    assert doc["decision"] == walk.name
    assert doc["recommendation"] == {"verdict": "WALK_AWAY", "revised_from": "CONDITIONAL", "revised": True}
    rows = {r["kind"]: r for r in doc["dependents"]}
    assert not rows["draft"]["basis_current"] and rows["draft"]["disposition"] == "corrected"
    assert "now WALK_AWAY" in rows["draft"]["replacement_text"] and "-40000 cents" in rows["draft"]["replacement_text"]
    assert rows["outreach"]["disposition"] == "cancelled" and rows["commitment"]["disposition"] == "zeroed"
    assert doc["treasury"] == {"committed_cents": 0, "cash_collected_cents": 0, "pending_founder_cents": 0,
                               "acted_outside_greg_cents": 0}
    assert {p.name: p.read_bytes() for p in deps.iterdir()} == before, "a dependent was edited"
    assert body.journal.replay("mission.appraised")[-1].payload["verdict"] == "VERIFIED"

    # Edited consequences (outreach quietly re-armed) are refuted by the appraiser's re-derivation.
    output = [r.payload["result"].get("output") for r in body.ledger.by_type("receipt")
              if isinstance(r.payload["result"].get("output"), dict) and "consequences" in r.payload["result"]["output"]][-1]
    root = Layout(home).home / "deliveries"
    assert pilots.verify_delivery(output, root)[0]
    path = Path(output["consequences"]["path"])
    tampered = json.loads(path.read_text())
    tampered["dependents"] = [{**r, "disposition": "held_for_founder"} if r["kind"] == "outreach" else r
                              for r in tampered["dependents"]]
    path.write_text(json.dumps(tampered, indent=1, sort_keys=True) + "\n")
    ok, why = pilots.verify_delivery(output, root)
    assert not ok and "consequences differ" in why, why
    # and a receipt that claims a different prior verdict than the superseded file holds is refuted too
    forged = {**output, "consequences": {**output["consequences"], "revised_from": "PROPOSE"}}
    assert not pilots.verify_delivery(forged, root)[0]
    body.close()


def test_a_go_holds_outreach_for_the_founder_and_commits_nothing():
    decision = underwrite([warranty_record(), WARRANTY_RECON])
    assert decision["verdict"] == "PROPOSE"
    name = f"pilot-{decision['basis_digest'][7:23]}.json"
    deps = [{"name": n, "sha256": "x", "packet": p} for n, p in (
        ("d.json", {"kind": "draft", "basis": name}),
        ("o.json", {"kind": "outreach", "basis": name}),
        ("c.json", {"kind": "commitment", "basis": name, "amount_cents": 30000}),
        ("old.json", {"kind": "draft", "basis": "pilot-older.json"}))]
    doc = pilots.consequences(decision, name, None, deps)
    assert [r["disposition"] for r in doc["dependents"]] == ["stands", "held_for_founder", "pending_founder", "corrected"]
    assert doc["treasury"] == {"committed_cents": 0, "cash_collected_cents": 0, "pending_founder_cents": 30000,
                               "acted_outside_greg_cents": 0}
    assert doc["recommendation"]["revised"] is False


def test_a_malformed_dependent_is_refused(tmp_path):
    (tmp_path / "bad.json").write_text(json.dumps({"kind": "commitment", "basis": "pilot-x.json", "amount_cents": "500"}))
    with pytest.raises(CapabilityError, match="amount_cents"):
        pilots.read_dependents(tmp_path)
    (tmp_path / "bad.json").write_text(json.dumps({"kind": "tweet", "basis": "pilot-x.json"}))
    with pytest.raises(CapabilityError, match="kind must be"):
        pilots.read_dependents(tmp_path)


def test_a_dependent_that_already_acted_is_never_silently_cancelled():
    decision = underwrite([record(), RECON])
    assert decision["verdict"] == "WALK_AWAY"
    name = f"pilot-{decision['basis_digest'][7:23]}.json"
    deps = [{"name": n, "sha256": "x", "packet": p} for n, p in (
        ("sent.json", {"kind": "outreach", "basis": "pilot-old.json", "state": "sent"}),
        ("paid.json", {"kind": "commitment", "basis": "pilot-old.json", "amount_cents": 50000, "state": "collected"}),
        ("prep.json", {"kind": "delivery_prep", "basis": name}))]
    doc = pilots.consequences(decision, name, "CONDITIONAL", deps)
    assert [r["disposition"] for r in doc["dependents"]] == ["reconcile_required", "reconcile_required", "suspended"]
    assert doc["treasury"]["acted_outside_greg_cents"] == 50000 and doc["treasury"]["committed_cents"] == 0


# -- transfer to business exports the rule was not written for (greg/pilot_domains.py) --------------------------------

def _export(domain, rows, **extra):
    return {"kind": "domain.records", "event_id": "export", "domain": domain, "as_of": "2026-06-30", "rows": rows,
            "fee_cents": 30000, "delivery_cost_cents": 12000, **extra}


def _invoice(i, billed):
    return {"invoice_line": f"I{i}", "ordered_price_cents": 1000, "billed_price_cents": billed, "received": 10,
            "billed_quantity": 10}


NOTHING_SOLVED = {"kind": "incumbent.reconciliation", "event_id": "buyer", "resolved_case_ids": []}


def test_an_export_is_proposed_only_once_the_buyer_confirms_the_deciding_cases(tmp_path):
    """On GREG's mission path: the export alone is a lead, the decision names the two largest cases, one is wrong."""
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "invoices"
    packets.mkdir()
    rows = [_invoice(1, 1000), _invoice(2, 3000), _invoice(3, 2900), _invoice(4, 2800)]
    (packets / "01.json").write_text(json.dumps(_export("invoice_discrepancies", rows)))
    (packets / "02.json").write_text(json.dumps(NOTHING_SOLVED))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(packets_dir=str(packets), standing=True,
                                                              preauthorize_delivery=True, cadence_seconds=60)))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        _tick(body, clock, 2)
        first = json.loads(_decisions(home)[-1].read_text())["decision"]
        assert first["verdict"] == "CONDITIONAL" and first["economics"]["confirm_next"] == ["I2", "I3"]
        (packets / "03.json").write_text(json.dumps({"kind": "case.confirmation", "event_id": "clerk-1",
                                                     "confirmed_case_ids": ["I2"], "refuted_case_ids": ["I3"]}))
        _tick(body, clock, 2, seconds=90)
        second = json.loads(_decisions(home)[-1].read_text())["decision"]
        assert second["verdict"] == "CONDITIONAL" and second["economics"]["confirm_next"] == ["I4"]
        (packets / "04.json").write_text(json.dumps({"kind": "case.confirmation", "event_id": "clerk-2",
                                                     "confirmed_case_ids": ["I4"], "refuted_case_ids": []}))
        _tick(body, clock, 2, seconds=90)
        last = json.loads(_decisions(home)[-1].read_text())["decision"]
        assert last["verdict"] == "PROPOSE" and last["economics"]["buyer_net_cents"] == 38000 - 30000
        assert {e.payload["verdict"] for e in body.journal.replay("mission.appraised")} == {"VERIFIED"}


def test_a_gap_without_a_stated_value_is_an_abstention_not_an_estimate():
    gaps = [{"work_order": f"M{i}", "signed_off": i > 6} for i in range(1, 20)]
    decision = underwrite([_export("maintenance_documents", gaps), NOTHING_SOLVED])
    assert decision["verdict"] == "ABSTAIN" and len(decision["economics"]["cases_without_a_value"]) == 6
    assert decision["economics"]["buyer_benefit_cents"] == 0
    # with the contract's own penalties in the export it decides, after confirmation like any export
    priced = [{**g, "contract_penalty_cents": 9000} for g in gaps]
    assert underwrite([_export("maintenance_documents", priced), NOTHING_SOLVED])["economics"]["confirm_next"] \
        == ["M1", "M2", "M3", "M4"]
    # and a fee below our own cost is a walk-away whatever the gaps are worth
    assert underwrite([_export("maintenance_documents", gaps, fee_cents=9000), NOTHING_SOLVED])["verdict"] == "WALK_AWAY"


def test_a_malformed_export_or_a_contradicting_confirmation_is_refused():
    from greg.pilot_underwriting import UnderwritingError
    good = _export("invoice_discrepancies", [_invoice(1, 9000)])

    def said(event, yes, no):
        return {"kind": "case.confirmation", "event_id": event, "confirmed_case_ids": yes, "refuted_case_ids": no}

    for packets in ([{**good, "domain": "horoscopes"}], [{**good, "rows": [{"invoice_line": "I1"}]}],
                    [{**good, "rows": [{**_invoice(1, 9000), "received": -1}]}],
                    [good, said("a", ["I9"], [])], [good, said("a", ["I1"], ["I1"])],
                    [good, said("a", ["I1"], []), said("b", [], ["I1"])]):
        with pytest.raises(UnderwritingError):
            underwrite(packets)
