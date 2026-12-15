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
