"""Section 13 rehearsal on a real body: a standing pilot-decision mission through GREG's mission path.

A founder-signed standing mission watches a folder of evidence packets. The first decision is CONDITIONAL
(a flag alone proves no remaining work). The buyer's reconciliation arrives and a new decision supersedes it:
WALK_AWAY. A replayed reconciliation and a new logo on the original report change nothing and deliver
nothing. Every delivery is re-derived by the independent appraiser; an edited decision file is refuted.
Synthetic fixture (test key, no network); nothing is sent, billed or contacted.
"""
import json
from pathlib import Path

import pytest

from greg import pilots
from greg.body import Body, Layout
from greg.templates import pilot_decision
from tests.greg_fixtures import Clock, drop, make_body, signed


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
